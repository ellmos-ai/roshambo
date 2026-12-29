#!/usr/bin/env python3
"""Package, deploy, and tear down the ``roshambo-demo`` Lambda Function URL.

Plain boto3 + zipfile, matching ``deploy_lambda.py`` (see ``infra/README.md`` for why this
repository does not use SAM/CDK/CloudFormation). This script covers the **archived static
web app** (``demo/app.py`` behind ``demo/lambda_entry.py``'s Mangum adapter) -- a
different function from ``deploy_lambda.py``'s ``roshambo-worker``. The web app serves
fixed example data: it needs no CockroachDB, no Bedrock, no S3, no DSN and no certificate.

Subcommands
-----------

``package``      Build ``roshambo-demo.zip``: ``demo/`` (app + Lambda adapter + static
                 frontend, not the standalone scripts), ``assets/`` (logo/favicon
                 ``demo/app.py`` mounts at ``/assets``) and the runtime dependencies
                 (``mangum``, ``fastapi``, ``starlette``, ``pydantic``) as
                 Lambda-compatible (manylinux) wheels regardless of the platform this
                 script runs on. Deliberately **no** ``uvicorn`` -- Mangum replaces it.
``create-role``  Create or update the least-privilege execution role: CloudWatch Logs
                 only (``AWSLambdaBasicExecutionRole``), nothing else.
``deploy``       Create or update the Lambda function from a packaged zip, with a
                 **reserved concurrency of 5** as a cost brake (see "Cost guard" below).
                 The environment is replaced by ``ROSHAMBO_ARCHIVE_MODE=1``.
``enable-url``   Create the public Function URL (``AuthType=NONE``) and the matching
                 resource policy statements that actually allow anonymous invocation --
                 ``AuthType=NONE`` alone still returns 403.
``teardown``     Best-effort delete of the function, its Function URL, its role, and
                 its log group. Not a transactional stack deletion, same caveat as
                 ``deploy_lambda.py``.

Why a second script instead of extending ``deploy_lambda.py``
---------------------------------------------------------------

``deploy_lambda.py`` packages ``src/roshambo`` alone at the zip root and its execution
role needs Bedrock + S3. This function packages ``demo/`` (handler
``demo.lambda_entry.handler``), a web framework instead of a Bedrock client, and its role
needs nothing but log-write access. Two small scripts stay legible.

Cost guard
----------

The endpoint has no authentication. ``ReservedConcurrentExecutions=5`` caps concurrent
invocations regardless of request volume. It is a cost brake, not a security control.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
DEMO_DIR = REPO_ROOT / "demo"
ASSETS_DIR = REPO_ROOT / "assets"
INFRA_DIR = Path(__file__).resolve().parent
BUILD_DIR = INFRA_DIR / "build"
DEFAULT_ZIP_PATH = BUILD_DIR / "roshambo-demo.zip"

FUNCTION_NAME = "roshambo-demo"
ROLE_NAME = "roshambo-demo-lambda-role"
HANDLER = "demo.lambda_entry.handler"
BASIC_EXECUTION_POLICY_ARN = "arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole"
FUNCTION_DESCRIPTION = "Roshambo archived static demo (example data only)."
ROLE_DESCRIPTION = "Execution role for the roshambo-demo Lambda: own log group only."

# Only the files the running app actually imports -- not the standalone scripts
# (`run_collision_demo.py`, `run_story.py`, `local_agent_worker.py`) or `multivendor/`,
# which are demo tooling, not part of the served app. Keeping the package to what
# `demo.lambda_entry`/`demo.app` import keeps the zip small and avoids shipping a
# script that itself has an unused top-level `import boto3` into an environment that
# does not carry boto3.
DEMO_FILES = ["__init__.py", "app.py", "lambda_entry.py"]
DEMO_DIRS = ["static"]

PACKAGE_DEPENDENCIES = [
    "mangum>=0.19",
    "fastapi>=0.110",
    "starlette",
    "pydantic",
]

# Same limits as deploy_lambda.py -- see that file's module docstring for the source.
DIRECT_UPLOAD_LIMIT_BYTES = 50 * 1024 * 1024
UNZIPPED_LIMIT_BYTES = 250 * 1024 * 1024

PLATFORM_TAGS = {
    "x86_64": "manylinux2014_x86_64",
    "arm64": "manylinux2014_aarch64",
}


class DeployError(RuntimeError):
    """Raised for problems this script can explain better than a bare traceback."""


# --------------------------------------------------------------------------- package


def cmd_package(args: argparse.Namespace) -> None:
    if args.arch not in PLATFORM_TAGS:
        raise DeployError(f"--arch must be one of {sorted(PLATFORM_TAGS)}, got {args.arch!r}")

    output_path = Path(args.output) if args.output else DEFAULT_ZIP_PATH
    build_dir = BUILD_DIR / "demo_package"
    if build_dir.exists():
        shutil.rmtree(build_dir)
    build_dir.mkdir(parents=True, exist_ok=True)

    platform_tag = PLATFORM_TAGS[args.arch]
    print(
        f"Downloading Lambda-compatible wheels ({platform_tag}, "
        f"python {args.python_version}) for: {', '.join(PACKAGE_DEPENDENCIES)}"
    )
    pip_cmd = [
        sys.executable,
        "-m",
        "pip",
        "install",
        "--platform",
        platform_tag,
        "--target",
        str(build_dir),
        "--implementation",
        "cp",
        "--python-version",
        args.python_version,
        "--only-binary=:all:",
        "--no-compile",
        *PACKAGE_DEPENDENCIES,
    ]
    result = subprocess.run(pip_cmd, capture_output=True, text=True)
    if result.returncode != 0:
        raise DeployError(
            "pip install for Lambda-target wheels failed (see infra/README.md for the "
            "cross-platform pip flags this relies on):\n"
            f"{result.stdout}\n{result.stderr}"
        )
    print(result.stdout.strip().splitlines()[-1] if result.stdout.strip() else "pip: ok")

    print(f"Copying {DEMO_DIR} -> {build_dir / 'demo'}")
    _copy_demo_tree(DEMO_DIR, build_dir / "demo")

    print(f"Copying {ASSETS_DIR} -> {build_dir / 'assets'}")
    _copy_source_tree(ASSETS_DIR, build_dir / "assets")

    output_path.parent.mkdir(parents=True, exist_ok=True)
    if output_path.exists():
        output_path.unlink()
    _zip_directory(build_dir, output_path)

    size = output_path.stat().st_size
    print(f"Wrote {output_path} ({size / 1024 / 1024:.1f} MiB)")
    if size > UNZIPPED_LIMIT_BYTES:
        raise DeployError(
            f"package is {size} bytes, over Lambda's 250 MiB unzipped limit -- "
            "trim dependencies or split into a layer"
        )
    if size > DIRECT_UPLOAD_LIMIT_BYTES:
        print(
            "WARNING: package exceeds the 50 MiB direct-upload limit. `deploy` will need "
            "an S3 staging bucket for this zip; that path is not implemented in this "
            "script (see infra/README.md)."
        )


def _copy_demo_tree(src: Path, dst: Path) -> None:
    """Copy only the files/dirs the running app imports -- see ``DEMO_FILES``/``DEMO_DIRS``."""
    dst.mkdir(parents=True, exist_ok=True)
    for name in DEMO_FILES:
        item = src / name
        if item.is_file():
            shutil.copy2(item, dst / name)
    for name in DEMO_DIRS:
        item = src / name
        if item.is_dir():
            _copy_source_tree(item, dst / name)


def _copy_source_tree(src: Path, dst: Path) -> None:
    """Copy ``src`` into ``dst``, skipping ``__pycache__`` and ``.pyc`` files.

    Same AWS guidance as ``deploy_lambda.py``'s identical helper: bytecode compiled on a
    different architecture/Python build than the Lambda execution environment can be
    incompatible.
    """
    dst.mkdir(parents=True, exist_ok=True)
    for item in src.iterdir():
        if item.name == "__pycache__":
            continue
        if item.is_dir():
            _copy_source_tree(item, dst / item.name)
        elif item.suffix != ".pyc":
            shutil.copy2(item, dst / item.name)


def _zip_directory(root: Path, output_path: Path) -> None:
    """Zip the contents of ``root`` at the archive root (Lambda requires this layout).

    ``path.relative_to(root)`` yields a ``WindowsPath`` on this host; verified
    empirically that ``zipfile`` still writes forward-slash archive entry names from
    it (``ZipInfo.from_file`` normalizes the separator), so this does not need an
    explicit ``.as_posix()`` -- noted here because it is exactly the kind of thing that
    looks fine on this OS and silently breaks the unzip on Lambda's Linux runtime if it
    were ever not true.
    """
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(root.rglob("*")):
            if path.is_dir():
                continue
            if "__pycache__" in path.parts or path.suffix == ".pyc":
                continue
            zf.write(path, path.relative_to(root))


# ------------------------------------------------------------------------ create-role


def cmd_create_role(args: argparse.Namespace) -> None:
    boto3 = _import_boto3()
    iam = boto3.client("iam")

    trust_policy = json.loads((INFRA_DIR / "iam_trust_policy.json").read_text(encoding="utf-8"))

    role_name = args.role_name
    try:
        role = iam.create_role(
            RoleName=role_name,
            AssumeRolePolicyDocument=json.dumps(trust_policy),
            Description=ROLE_DESCRIPTION,
        )
        role_arn = role["Role"]["Arn"]
        print(f"created role {role_arn}")
    except iam.exceptions.EntityAlreadyExistsException:
        role = iam.get_role(RoleName=role_name)
        role_arn = role["Role"]["Arn"]
        iam.update_role(RoleName=role_name, Description=ROLE_DESCRIPTION)
        print(f"role {role_arn} already exists, reusing it")

    iam.attach_role_policy(RoleName=role_name, PolicyArn=BASIC_EXECUTION_POLICY_ARN)
    print(f"attached {BASIC_EXECUTION_POLICY_ARN} to {role_name}")
    print(role_arn)


# ---------------------------------------------------------------------------- deploy


def cmd_deploy(args: argparse.Namespace) -> None:
    env_vars = _demo_environment()
    boto3 = _import_boto3()

    zip_path = Path(args.zip) if args.zip else DEFAULT_ZIP_PATH
    if not zip_path.is_file():
        raise DeployError(f"{zip_path} does not exist -- run `package` first")
    zip_bytes = zip_path.read_bytes()
    if len(zip_bytes) > DIRECT_UPLOAD_LIMIT_BYTES:
        raise DeployError(
            f"{zip_path} is {len(zip_bytes)} bytes, over the 50 MiB direct-upload limit. "
            "Upload it to S3 yourself and pass --s3-bucket/--s3-key (not implemented here)."
        )

    lam = boto3.client("lambda")
    region = os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION") or "eu-central-1"

    if args.role_arn:
        role_arn = args.role_arn
    else:
        iam = boto3.client("iam")
        role_arn = iam.get_role(RoleName=args.role_name)["Role"]["Arn"]

    try:
        response = lam.create_function(
            FunctionName=args.function_name,
            Runtime=args.runtime,
            Role=role_arn,
            Handler=HANDLER,
            Code={"ZipFile": zip_bytes},
            Timeout=args.timeout,
            MemorySize=args.memory,
            Environment={"Variables": env_vars},
            Architectures=[args.arch],
            Description=FUNCTION_DESCRIPTION,
        )
        print(f"created function {response['FunctionArn']}")
    except lam.exceptions.ResourceConflictException:
        print(f"function {args.function_name} already exists, updating it")
        lam.update_function_code(FunctionName=args.function_name, ZipFile=zip_bytes)
        _wait_for_update_settled(lam, args.function_name)
        lam.update_function_configuration(
            FunctionName=args.function_name,
            Role=role_arn,
            Handler=HANDLER,
            Timeout=args.timeout,
            MemorySize=args.memory,
            Environment={"Variables": env_vars},
            Description=FUNCTION_DESCRIPTION,
        )
        _wait_for_update_settled(lam, args.function_name)
        print(f"updated function code and configuration for {args.function_name}")
    except lam.exceptions.InvalidParameterValueException as exc:
        if "role" in str(exc).lower() and not args.no_retry:
            # Same IAM-propagation gotcha as deploy_lambda.py -- see that file.
            print("role not yet assumable by Lambda (IAM propagation delay) -- retrying in 8s")
            time.sleep(8)
            args.no_retry = True
            cmd_deploy(args)
            return
        raise DeployError(str(exc)) from exc

    try:
        lam.put_function_concurrency(
            FunctionName=args.function_name,
            ReservedConcurrentExecutions=args.reserved_concurrency,
        )
        print(
            f"set reserved concurrency to {args.reserved_concurrency} "
            "(hard cap on concurrent invocations -- see module docstring, 'Cost guard')"
        )
    except lam.exceptions.InvalidParameterValueException as exc:
        # AWS reserves a minimum of 10 unreserved concurrent executions across the whole
        # account at all times. A brand-new/low-usage account's own account-level
        # ConcurrentExecutions limit can be as low as 10 (get-account-settings), which
        # makes ANY nonzero ReservedConcurrentExecutions here mathematically impossible
        # without an AWS support limit-increase request -- not something this script can
        # do for you. Not fatal: the account's own low total limit is itself a cost
        # guard at least as strict as the one this flag would have added.
        print(
            f"WARNING: could not set reserved concurrency ({exc}). Likely cause: the "
            "account's own Lambda ConcurrentExecutions limit is at or near AWS's "
            "mandatory 10-execution unreserved floor (check: aws lambda "
            "get-account-settings). The account-wide limit still caps concurrent "
            "invocations of this function, just without a per-function reservation -- "
            "request an AWS service quota increase for "
            "'Concurrent executions' if a firmer per-function cap is needed."
        )
    print(f"region: {region}")


def _wait_for_update_settled(lam: Any, function_name: str, *, attempts: int = 10) -> None:
    """Same rationale as ``deploy_lambda.py``'s identical helper: Lambda serializes
    config/code updates, and a second update while the first is `InProgress` is rejected.
    """
    for _ in range(attempts):
        state = lam.get_function_configuration(FunctionName=function_name)
        if state.get("LastUpdateStatus") != "InProgress":
            return
        time.sleep(2)


def _demo_environment() -> dict[str, str]:
    """Lambda environment variables for the archived demo function.

    The static archive never connects to CockroachDB or AWS Bedrock, so no
    ``ROSHAMBO_DSN`` or Bedrock configuration is passed into the Lambda runtime.
    """
    return {"ROSHAMBO_ARCHIVE_MODE": "1"}


# -------------------------------------------------------------------------- enable-url


def cmd_enable_url(args: argparse.Namespace) -> None:
    boto3 = _import_boto3()
    lam = boto3.client("lambda")

    try:
        response = lam.create_function_url_config(
            FunctionName=args.function_name,
            AuthType="NONE",
        )
        function_url = response["FunctionUrl"]
        print(f"created Function URL: {function_url}")
    except lam.exceptions.ResourceConflictException:
        response = lam.get_function_url_config(FunctionName=args.function_name)
        function_url = response["FunctionUrl"]
        print(f"Function URL already exists: {function_url}")

    # AuthType=NONE alone still returns 403 to anonymous callers -- it only means "no
    # IAM SigV4 required", not "public". Public invocation additionally needs BOTH
    # resource-based policy statements below. Since October 2025, AWS requires both
    # lambda:InvokeFunctionUrl AND lambda:InvokeFunction on new function URLs -- a
    # function URL with only the first (the pre-October-2025 shape, and what a naive
    # single add-permission call produces) returns exactly this 403
    # {"Message":"Forbidden...urls-auth.html"} with no other symptom. Confirmed against
    # docs.aws.amazon.com/lambda/latest/dg/urls-auth.html, "Using the NONE auth type",
    # 2026-07-30 -- not guessed.
    try:
        lam.add_permission(
            FunctionName=args.function_name,
            StatementId="FunctionURLAllowPublicAccess",
            Action="lambda:InvokeFunctionUrl",
            Principal="*",
            FunctionUrlAuthType="NONE",
        )
        print("added public invoke permission (FunctionURLAllowPublicAccess)")
    except lam.exceptions.ResourceConflictException:
        print("public invoke permission (InvokeFunctionUrl) already present")
    try:
        lam.add_permission(
            FunctionName=args.function_name,
            StatementId="FunctionURLInvokeAllowPublicAccess",
            Action="lambda:InvokeFunction",
            Principal="*",
            InvokedViaFunctionUrl=True,
        )
        print("added public invoke permission (FunctionURLInvokeAllowPublicAccess)")
    except lam.exceptions.ResourceConflictException:
        print("public invoke permission (InvokeFunction) already present")

    print(function_url)


# -------------------------------------------------------------------------- teardown


def cmd_teardown(args: argparse.Namespace) -> None:
    boto3 = _import_boto3()
    lam = boto3.client("lambda")
    iam = boto3.client("iam")
    logs = boto3.client("logs")

    try:
        lam.delete_function_url_config(FunctionName=args.function_name)
        print(f"deleted Function URL config for {args.function_name}")
    except lam.exceptions.ResourceNotFoundException:
        print(f"Function URL config for {args.function_name} already gone")

    try:
        lam.delete_function(FunctionName=args.function_name)
        print(f"deleted function {args.function_name}")
    except lam.exceptions.ResourceNotFoundException:
        print(f"function {args.function_name} already gone")

    if not args.keep_role:
        try:
            iam.detach_role_policy(RoleName=args.role_name, PolicyArn=BASIC_EXECUTION_POLICY_ARN)
        except iam.exceptions.NoSuchEntityException:
            pass
        try:
            iam.delete_role(RoleName=args.role_name)
            print(f"deleted role {args.role_name}")
        except iam.exceptions.NoSuchEntityException:
            print(f"role {args.role_name} already gone")

    if not args.keep_logs:
        log_group = f"/aws/lambda/{args.function_name}"
        try:
            logs.delete_log_group(logGroupName=log_group)
            print(f"deleted log group {log_group}")
        except logs.exceptions.ResourceNotFoundException:
            print(f"log group {log_group} already gone")

    print(
        "teardown is best-effort, not a transactional stack deletion -- verify in the "
        "console that no roshambo-demo resources remain billable (see infra/README.md)"
    )


# ----------------------------------------------------------------------------- shared


def _import_boto3() -> Any:
    try:
        import boto3
    except ImportError as exc:
        raise DeployError(
            "this subcommand needs boto3. Install with: pip install 'roshambo[aws]' "
            "or: pip install boto3"
        ) from exc
    return boto3


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Package, deploy, and tear down the roshambo-demo Lambda Function URL."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_package = sub.add_parser("package", help="build the deployment zip")
    p_package.add_argument("--output", help=f"zip output path (default: {DEFAULT_ZIP_PATH})")
    p_package.add_argument("--python-version", default="3.12")
    p_package.add_argument("--arch", default="x86_64", choices=sorted(PLATFORM_TAGS))
    p_package.set_defaults(func=cmd_package)

    p_role = sub.add_parser("create-role", help="create/update the least-privilege execution role")
    p_role.add_argument("--role-name", default=ROLE_NAME)
    p_role.set_defaults(func=cmd_create_role)

    p_deploy = sub.add_parser("deploy", help="create/update the Lambda function")
    p_deploy.add_argument("--zip", help=f"path to the packaged zip (default: {DEFAULT_ZIP_PATH})")
    p_deploy.add_argument("--function-name", default=FUNCTION_NAME)
    p_deploy.add_argument("--role-name", default=ROLE_NAME, help="looked up if --role-arn is unset")
    p_deploy.add_argument("--role-arn", help="skip the IAM lookup, use this role ARN directly")
    p_deploy.add_argument("--runtime", default="python3.12")
    p_deploy.add_argument("--arch", default="x86_64", choices=sorted(PLATFORM_TAGS))
    p_deploy.add_argument("--memory", type=int, default=512)
    p_deploy.add_argument("--timeout", type=int, default=15)
    p_deploy.add_argument("--reserved-concurrency", type=int, default=5)
    p_deploy.add_argument("--no-retry", action="store_true", help=argparse.SUPPRESS)
    p_deploy.set_defaults(func=cmd_deploy)

    p_url = sub.add_parser("enable-url", help="create the public Function URL")
    p_url.add_argument("--function-name", default=FUNCTION_NAME)
    p_url.set_defaults(func=cmd_enable_url)

    p_teardown = sub.add_parser("teardown", help="best-effort delete of function/role/logs")
    p_teardown.add_argument("--function-name", default=FUNCTION_NAME)
    p_teardown.add_argument("--role-name", default=ROLE_NAME)
    p_teardown.add_argument("--keep-role", action="store_true")
    p_teardown.add_argument("--keep-logs", action="store_true")
    p_teardown.set_defaults(func=cmd_teardown)

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        args.func(args)
    except DeployError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # boto3 ClientError etc: fail clearly, not with a raw traceback
        print(f"error: {type(exc).__name__}: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
