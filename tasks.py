"""Project task runner commands."""

import base64
import datetime as dt
import json
import os
import pathlib
import random
import re
import secrets
import shlex
import shutil
import socket
import tempfile
import textwrap
import typing as t
import uuid
import warnings
from collections import Counter
from pathlib import Path

import edwh
import edwh.tasks
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from dotenv import load_dotenv
from edwh import DOCKER_COMPOSE
from edwh.__about__ import __version__ as EDWH_VERSION
from edwh.tasks import LintOutput, OutputMode, run_command_with_output, warn_plugin_version_check
from ewok import Context, task
from invoke.exceptions import Exit
from tabulate import tabulate
from termcolor import cprint
from tqdm import tqdm

# local:
from shared_code.util.env.site_access import SITE_ACCESS_KEY, SiteAccess
from shared_code.util.env.state_of_development import STATE_OF_DEVELOPMENT_KEY, StateOfDevelopment
from task_support import py4web_call

MINIMAL_REQUIRED_EDWH_VERSION = "1.10.0"

warn_plugin_version_check(EDWH_VERSION, MINIMAL_REQUIRED_EDWH_VERSION, "edwh")

SHARED_CODE = Path("shared_code")
BOOTSTRAP_PATH = SHARED_CODE / "modules/css/bootstrap/"
DEFAULT_UNSAFE_PASSWORD = "test"  # noqa: S105 only used locally on dev machines
NON_IDENTIFIER_CHARS_RE = re.compile(r"[^0-9A-Za-z_]+")
DUPLICATE_UNDERSCORES_RE = re.compile(r"_+")
PRETTIER_INCLUDE = (
    "**/*.js",
    "**/*.ts",
    "py4web/apps/*/assets/css/**/*.scss",
    "**/*.md",
)
# Downloaded Bootstrap sources and tool caches are not ours to format; prettier only reads the root `.gitignore`.
PRETTIER_EXCLUDE = (
    "superset/**",
    "venv/**",
    "shared_code/modules/css/bootstrap/**",
    ".pytest_cache/**",
)
PRETTIER_PATTERNS = shlex.join([*PRETTIER_INCLUDE, *(f"!{pattern}" for pattern in PRETTIER_EXCLUDE)])


def state_of_development_from_dotenv() -> StateOfDevelopment:
    """Load the state of development from the `STATE_OF_DEVELOPMENT` key in .env."""
    return StateOfDevelopment.from_key(edwh.get_env_value(STATE_OF_DEVELOPMENT_KEY))


def download_with_files_plugin(c: Context, download_url: str, output_file: Path, unpack: bool = False) -> bool:
    """Download a file/directory via `edwh-files-plugin` if available."""
    try:
        from edwh_files_plugin.files_plugin import download as file_download
    except ImportError:
        warnings.warn("`edwh-files-plugin` not installed, can't download setup bootstrap data.", stacklevel=2)
        return False

    file_download(c, download_url=download_url, output_file=output_file, unpack=unpack)
    return True


@task()
def generate_jwt_key(c: Context, overwrite: bool = False) -> str:
    """Generate a random JWT key."""
    shared_keys = Path("shared_keys")
    shared_keys.mkdir(exist_ok=True)

    edwh.tasks.set_permissions(c, str(shared_keys), filepermissions=660, directorypermissions=2770)

    key_file = shared_keys / "jwt.key"

    if overwrite:
        key_file.unlink(missing_ok=True)

    try:
        private_key = key_file.read_text()
    except FileNotFoundError:
        private_key = secrets.token_hex(4096)
        key_file.touch(mode=0o660)
        key_file.write_text(private_key)

    return private_key


@task()
def generate_eduv_placeholder_certificate(c: Context, overwrite: bool = False) -> None:
    """Generate a self-signed Edu-V client certificate to publish on ONT/TEST until the PKIoverheid one arrives.

    The JWKS endpoint ignores self-signed certificates on PRD, so this placeholder is never published there.
    """
    if not state_of_development_from_dotenv().is_ontwikkel():
        print("Skipping Edu-V placeholder certificate: only used on ONT/TEST")
        return

    if edwh.get_env_value("EDUV_GENERATE_PLACEHOLDER_CERTIFICATE", default="1") == "0":
        print("Skipping Edu-V placeholder certificate: using real certificates")
        return

    eduv_keys = Path("shared_keys") / "eduv"
    eduv_keys.mkdir(parents=True, exist_ok=True)

    key_file = eduv_keys / "placeholder.key"
    certificate_file = eduv_keys / "placeholder.crt"

    if certificate_file.exists() and not overwrite:
        print(f"{certificate_file} already exists, use --overwrite to replace it")
        return

    c.run(
        "openssl req -x509 -newkey rsa:3072 -nodes -days 365 "
        f"-subj '/CN=Edu-V placeholder (not PKIoverheid)' -keyout {key_file} -out {certificate_file}"
    )
    edwh.tasks.set_permissions(c, "shared_keys", filepermissions=660, directorypermissions=2770)


def load_eduv_certificate_chain(private_key_file: Path) -> list[x509.Certificate]:
    """Validate a delivered RSA key pair and order its certificate chain."""
    source = private_key_file.parent
    delivery_name = private_key_file.name.removesuffix(" private key.pem")
    certificate_file = source / f"{delivery_name}.pem"
    chain_file = source / f"{delivery_name} certificate chain.pem"

    private_key = serialization.load_pem_private_key(private_key_file.read_bytes(), password=None)
    certificates = x509.load_pem_x509_certificates(certificate_file.read_bytes())
    if chain_file.exists():
        certificates.extend(x509.load_pem_x509_certificates(chain_file.read_bytes()))

    if not isinstance(private_key, rsa.RSAPrivateKey):
        raise ValueError("Edu-V requires an RSA private key.")

    leaves = [cert for cert in certificates if cert.public_key() == private_key.public_key()]
    if not leaves:
        raise ValueError("The certificate does not match the private key.")

    chain = [leaves[0]]
    while chain[-1].issuer != chain[-1].subject:
        issuers = [cert for cert in certificates if cert.subject == chain[-1].issuer and cert not in chain]
        if not issuers:
            break

        issuer = issuers[0]
        chain[-1].verify_directly_issued_by(issuer)
        chain.append(issuer)

    return chain


@task()
def install_eduv_certificate(c: Context, directory: str, name: str = "real") -> None:
    """Install a delivered PEM certificate/key/chain from an extracted certificate folder."""
    if not re.fullmatch(r"[A-Za-z0-9_-]+", name) or name == "placeholder":
        raise ValueError(
            "Choose a signing-key name using letters, digits, underscores or hyphens, other than placeholder."
        )

    source = Path(directory).expanduser()
    private_keys = list(source.glob("* private key.pem"))
    if len(private_keys) != 1:
        raise ValueError("Expected exactly one '* private key.pem' in the certificate folder.")

    private_key_file = private_keys[0]
    chain = load_eduv_certificate_chain(private_key_file)

    destination = Path("shared_keys") / "eduv"
    key_file = destination / f"{name}.key"
    output_certificate = destination / f"{name}.crt"
    if key_file.exists() or output_certificate.exists():
        raise FileExistsError(f"{key_file} or {output_certificate} already exists; choose another --name.")

    destination.mkdir(parents=True, exist_ok=True)
    key_file.touch(mode=0o600)
    key_file.write_bytes(private_key_file.read_bytes())
    output_certificate.write_bytes(b"".join(cert.public_bytes(serialization.Encoding.PEM) for cert in chain))

    edwh.set_env_value(Path(".env"), "EDUV_GENERATE_PLACEHOLDER_CERTIFICATE", "0")
    edwh.set_env_value(Path(".env"), "EDUV_SIGNING_KEY_NAME", name)

    for suffix in ("key", "crt"):
        placeholder = destination / f"placeholder.{suffix}"
        if placeholder.exists():
            placeholder.rename(destination / f"placeholder.{suffix}.{uuid.uuid4().hex}.bak")

    edwh.tasks.set_permissions(c, "shared_keys", filepermissions=660, directorypermissions=2770)
    print(f"Installed {key_file} and {output_certificate}; updated .env and archived any placeholder.")
    print("Run `edwh up` to apply the configuration.")


def setup_eduv(c: Context, is_dev: bool, use_default: bool = False) -> None:
    """Configure Edu-V signing files and report whether installation is needed."""
    # pgq-scrapers bind-mounts this directory, and Compose refuses to start it while the source is missing
    (Path("shared_keys") / "eduv").mkdir(parents=True, exist_ok=True)

    if is_dev:
        edwh.check_env(
            key="EDUV_GENERATE_PLACEHOLDER_CERTIFICATE",
            default="1",
            comment="Generate a self-signed Edu-V placeholder on ONT/TEST? Set 0 if you have real certificates.",
            allowed_values=("0", "1"),
            force_default=use_default,
        )

    signing_key_name = edwh.check_env(
        key="EDUV_SIGNING_KEY_NAME",
        default="placeholder",
        comment="Edu-V signing certificate filename without .key/.crt, inside shared_keys/eduv.",
        force_default=use_default,
    )

    signing_key = Path("shared_keys") / "eduv" / f"{signing_key_name}.key"
    signing_certificate = signing_key.with_suffix(".crt")
    if signing_key_name != "placeholder" and signing_key.is_file() and signing_certificate.is_file():
        print(f"Edu-V signing files already installed: {signing_key} and {signing_certificate}.")
    else:
        print("Have real Edu-V certificates? Extract the delivery, then run:")
        print('  edwh local.install-eduv-certificate --directory "/path/to/extracted-folder"')
        print("This finds the PEM files, assembles the chain, installs the key/certificate, updates .env")
        print("and archives any placeholder. No manual copying or certificate-chain editing needed.")

    generate_eduv_placeholder_certificate(c)


@task()
def bundler_build(c: Context) -> None:
    """Run `bundle.build` if the edwh-bundler-plugin is installed."""
    try:
        from edwh_bundler_plugin import build
    except ImportError:
        warnings.warn("`edwh-bundler-plugin` not installed, can't perform static file building.", stacklevel=2)
        return

    try:
        ensure_bootstrap(c)

        build(c)
    except Exception as e:
        # failing build may not hinder the rest of setup
        warnings.warn(f"bundle.build failed ({e})", source=e, category=RuntimeWarning, stacklevel=2)


@task()
def uptimerobot_autoadd(c: Context) -> None:
    """Runs `auto-add` from the edwh-uptime-plugin.

    Only warns if that plugin is not installed (instead of stopping the program via an exception).
    """
    try:
        from edwh_uptime_plugin import tasks as edwh_uptime
    except ImportError:
        warnings.warn("`edwh-uptime-plugin` not installed, can't perform UptimeRobot auto-add.", stacklevel=4)
        return

    edwh_uptime.auto_add(c, quiet=True)


@task()
def pip_compile_all(c: Context) -> None:
    """Compile all requirements with hashes, retaining compatible existing pins."""
    c.run("edwh pip.compile shared_code/requirements.in --generate-hashes")
    c.run("edwh pip.compile py4web,migrate,pgq,playwright --generate-hashes")
    c.run("edwh pip.compile requirements-dev.in --generate-hashes")


@task()
def pip_bump_all(c: Context) -> None:
    """Bump all .txt files using `edwh pip.upgrade`.

    Requires pip-compile plugin 0.7 or newer for hash generation.
    """
    c.run("uv cache clean")
    c.run("edwh pip.upgrade shared_code/requirements.in --generate-hashes")
    c.run("edwh pip.upgrade py4web,migrate,pgq,playwright --generate-hashes")
    c.run("edwh pip.upgrade requirements-dev.in --generate-hashes")


@task()
def setup_smtp(_: Context, dotenv_path: Path, sod: str = "") -> None:
    """Ask the required .env keys to work with SMTP."""
    is_fake = (
        edwh.check_env(
            "SMTP_FAKE",
            "1" if sod in ("ONT", "TEST") else "0",
            "Set to 1 if you don't want to use an actual SMTP server.",
        )
        == "1"
    )

    if is_fake:
        # not much more to do then
        return

    smtp_server = edwh.check_env("SMTP_SERVER", "smtp.eu.mailgun.org:587", "SMTP Server with or without port")

    if ":" in smtp_server:
        server_part, port_part = smtp_server.split(":")
        edwh.set_env_value(dotenv_path, "SMTP_SERVER", server_part)
        edwh.set_env_value(dotenv_path, "SMTP_PORT", port_part)
    else:
        edwh.check_env("SMTP_PORT", "587", "SMTP Port")

    sender = edwh.check_env("SMTP_SENDER", "automaat@mail.openkeuzecatalogus.nl", "Email address to send mail from.")
    edwh.check_env("SMTP_USER", sender, "SMTP Login User")

    edwh.check_env("SMTP_PASSWORD", "", "SMTP Login Password")
    edwh.check_env("SMTP_TLS", "0", "Use (start)TLS? (1 for yunohost)")
    edwh.check_env("SMTP_SSL", "0", "Use SSL? (0 for yunohost)")


@task()
def setup_ai(_: Context, sod: StateOfDevelopment, use_default: bool = False) -> None:
    """Ask for the configured AI provider and its OpenRouter-compatible settings."""
    provider = edwh.check_env(
        key="AI_PROVIDER",
        default="mock" if sod.is_ontwikkel() else "disabled",
        comment="AI provider: disabled, mock, openrouter, or openai-compatible.",
        allowed_values=("disabled", "mock", "openrouter", "openai-compatible"),
        force_default=use_default,
    )
    if provider not in {"openrouter", "openai-compatible"}:
        return

    edwh.check_env(
        key="AI_MODEL",
        default="",
        comment="Model identifier, for example openai/gpt-5.",
        force_default=use_default,
    )
    edwh.check_env(
        key="AI_HOST",
        default="https://openrouter.ai/api/v1",
        comment="OpenRouter-compatible API base URL.",
        force_default=use_default,
    )
    edwh.check_env(
        key="AI_API_KEY",
        default="",
        comment="API key for the selected AI provider.",
        force_default=use_default,
    )


@task()
def setup_install_profile(_: Context, sod: StateOfDevelopment, use_default: bool = False) -> None:
    """Ask who may see this install, whether it runs the private app, and which Koppelpunt endpoint it reads."""
    edwh.check_env(
        key=SITE_ACCESS_KEY,
        default=SiteAccess.default_for(sod).value,
        comment="Who may see the site: public (everyone), login (any account) or members "
        "(admins, acceptance testers and members of an organisation, supplier or teaching team).",
        allowed_values=SiteAccess.options(),
        force_default=use_default,
    )

    private_app_enabled = (
        edwh.check_env(
            key="PRIVATE_APP_ENABLED",
            # the public mirror has no private app, matching the runtime detection
            default="1" if Path("py4web/apps/private").is_dir() else "0",
            comment="Run the private app (Visie-keuzemodule)? '0' hides it and every link to it.",
            allowed_values=("1", "0"),
            force_default=use_default,
        )
        == "1"
    )
    edwh.check_env(
        key="PDF_WORKERS",
        default="2" if private_app_enabled else "0",
        comment="Number of vision-PDF workers; only the private app renders vision PDFs.",
        force_default=use_default,
    )

    if sod.is_acceptatie():
        edwh.check_env(
            key="KENNISNET_CATALOGUE_BASE_URL",
            default="",
            comment="Koppelpunt ACC endpoint. Leave empty to use the production endpoint.",
        )


@task()
def setup_image_storage(c: Context, sod: StateOfDevelopment, use_default: bool = False) -> None:
    """Ask for local mock or Hetzner S3-compatible image-storage settings."""
    is_fake = (
        edwh.check_env(
            "IMAGE_STORAGE_FAKE",
            "1" if sod.is_ontwikkel() else "0",
            "Set to 1 to store images locally instead of in Hetzner Object Storage.",
            force_default=use_default,
        )
        == "1"
    )
    edwh.check_env(
        "IMAGE_STORAGE_HASH_SALT",
        edwh.tasks.generate_password(c, silent=True),
        "Salt used to create stable, non-guessable image filenames.",
        force_default=use_default,
    )

    if is_fake:
        edwh.check_env(
            "IMAGE_STORAGE_MOCK_PATH",
            "/shared_cache/image_uploads",
            "Local path for mock image uploads.",
            force_default=use_default,
        )
        return

    endpoint = edwh.check_env(
        "IMAGE_STORAGE_ENDPOINT_URL",
        "fsn1.your-objectstorage.com",
        "Hetzner Object Storage endpoint (without a bucket name).",
        force_default=use_default,
    )
    bucket = edwh.check_env(
        "IMAGE_STORAGE_BUCKET",
        "openkeuzecatalogus-images",
        "Public Hetzner Object Storage bucket for product images.",
        force_default=use_default,
    )
    edwh.check_env(
        "IMAGE_STORAGE_ACCESS_KEY_ID",
        "",
        "Hetzner Object Storage access key.",
        force_default=use_default,
    )
    edwh.check_env(
        "IMAGE_STORAGE_SECRET_ACCESS_KEY",
        "",
        "Hetzner Object Storage secret key.",
        force_default=use_default,
    )
    edwh.check_env(
        "IMAGE_STORAGE_PUBLIC_BASE_URL",
        f"https://{bucket}.{endpoint.removeprefix('https://').removeprefix('http://').rstrip('/')}",
        "Public base URL for the Hetzner bucket.",
        force_default=use_default,
    )


@task()
def fix_default_py4web_apps(c: Context) -> None:
    """Run `py4web setup` within the docker container to get default apps like `_dashboard`."""
    c.run(f"{DOCKER_COMPOSE} run --rm py4web py4web setup --yes apps")


@task()
def setup_sync(_: Context) -> None:
    """Ask the required .env keys to work with the poorman's sync."""
    edwh.check_env(
        key="DELEN_SYNC_ENDPOINT",
        default="https://delen.meteddie.nl/sync",
        comment="Poorman's Sync Endpoint",
    )

    edwh.check_env(
        key="DELEN_SYNC_JWT",
        default="",
        comment="JWT Token for Poorman's Sync",
    )

    edwh.check_env(
        key="DELEN_SYNC_PLATFORM",
        default="",
        comment="Platform the JWT token was provisioned to",
    )

    edwh.check_env(
        key="DELEN_SYNC_POLICY",
        default="all_known",
        comment=textwrap.dedent("""
            Determines how to handle first time syncing:
                  - 'full_history': Import all history for all records
                  - 'all_known': Start from each of the model rows currently known including deleted ones
                  - 'from_now': Start from the currently existing truth (filtered out removed rows)
                  """),
        allowed_values=("full_history", "all_known", "from_now"),
    )


@task()
def setup_testing_snapshot(c: Context, use_default: bool = False) -> str:
    """Configure and bootstrap `migrate/data/testing.snapshot`."""
    testing_snapshot_url = edwh.check_env(
        key="TESTING_SNAPSHOT_URL",
        default="",
        comment="Optional URL to fetch testing.snapshot data for test fixtures. Empty creates an empty directory.",
        force_default=use_default,
    )

    testing_snapshot_dir = Path("migrate/data/testing.snapshot")
    if testing_snapshot_dir.exists():
        print(f"Snapshot directory exists: {testing_snapshot_dir}")
    elif not testing_snapshot_url.strip():
        testing_snapshot_dir.mkdir(parents=True, exist_ok=True)
        print(f"Created empty snapshot directory: {testing_snapshot_dir}")
    else:
        if not download_with_files_plugin(
            c,
            download_url=testing_snapshot_url,
            output_file=testing_snapshot_dir,
            unpack=True,
        ):
            print(f"Skipped snapshot download for {testing_snapshot_dir}")

    return testing_snapshot_url


@task()
def setup_migrate_seed(_: Context, use_default: bool = False) -> str | None:
    """Configure old-server seed import settings for migrate."""
    migrate_seed_base_url = edwh.check_env(
        key="MIGRATE_SEED_BASE_URL",
        default="https://wizard.onzeleermiddelencatalogus.nl",
        comment="Optional base URL for old-server seed endpoints (migration fetches /seed/{table}).",
        force_default=use_default,
    )
    edwh.check_env(
        key="MIGRATE_SEED_BEARER_TOKEN",
        default="",
        comment="Optional bearer token for old-server seed endpoints.",
    )

    if not migrate_seed_base_url.strip():
        print("No MIGRATE_SEED_BASE_URL configured; seed migration will skip.")
        return None

    return migrate_seed_base_url


@task()
def setup_grist(_: Context, use_default: bool = False) -> None:
    """Ask the required .env keys to work with the Grist API."""
    edwh.check_env(
        key="GRIST_API",
        default="",
        comment="Optional API Key from Grist (via 'Profile Settings')",
        force_default=False,
    )

    edwh.check_env(
        key="GRIST_HOST",
        # default="education-warehouse.getgrist.com",
        default="grist.edwh.nl",
        comment="Domain (excl. http) where Grist is running",
        force_default=use_default,
    )

    edwh.check_env(
        "GRIST_DOCUMENT",
        # default="7GRXvFCr8qqn",
        default="4mBd3uMQEATC",
        comment="Grist Document ID to import from",
        force_default=use_default,
    )


@task()
def setup_py4web_password(c: Context, use_default: bool = False) -> None:
    """Set or generate a py4web password and store it in local env config."""
    if Path("py4web/password.txt").exists():
        print("Py4web password already set, rm password.txt to update/generate a new password. ")
        return

    with c.cd("py4web"):
        default_passwd = edwh.tasks.generate_password(c, silent=True)
        if use_default:
            password = default_passwd
        else:
            password = input(f"Py4web password (leave empty to accept '{default_passwd}'): ").strip() or default_passwd

        c.run(f"uvenv run py4web set_password -- --password {password}")
        edwh.set_env_value(Path(".env"), "PY4WEB_PASSWORD", password)
        print(f'Password set to: "{password}", keep it safe!')


def download_framework_from_git(url: str, git_directory: str, target_path: Path, tag: str | None = None) -> None:
    """Download a framework repository subtree into a local target directory."""
    from plumbum.cmd import git

    if not url.startswith("http"):
        url = f"https://github.com/{url}.git"

    with tempfile.TemporaryDirectory() as d:
        git_path = Path(d)
        git_path.mkdir(exist_ok=True)
        target_path.mkdir(exist_ok=True, parents=True)

        cmd = git["clone", "--branch", tag, "--depth", "1", url, git_path] if tag else git["clone", url, git_path]

        print("$", cmd)
        cmd()

        print("$ copy to", target_path)

        items = list((git_path / git_directory).iterdir())

        for item in tqdm(items):
            shutil.move(item, target_path)

        (target_path / ".gitignore").write_text("*")


@task()
def get_bootstrap(_: Context) -> None:
    """Fetch the Bootstrap SCSS sources used by the app theme."""
    version = edwh.check_env("BOOTSTRAP_VERSION", "v5.3.3", "Should match git tag on `twbs/bootstrap`")

    if not version.startswith("v"):
        version = f"v{version}"

    download_framework_from_git("twbs/bootstrap", "scss", BOOTSTRAP_PATH, tag=version)


@task()
def ensure_bootstrap(_: Context) -> None:
    """Ensure the Bootstrap SCSS sources exist locally before builds run."""
    if not (BOOTSTRAP_PATH / "bootstrap.scss").exists():
        get_bootstrap(_)


def default_eduv_output_path(input_path: str) -> Path:
    """Build the default generated EDU-V module path from the input spec filename."""
    module_name = NON_IDENTIFIER_CHARS_RE.sub("_", Path(input_path).stem)
    module_name = DUPLICATE_UNDERSCORES_RE.sub("_", module_name).strip("_")
    return Path("shared_code/modules/scrapers/eduv/generated") / f"{module_name}.py"


@task()
def dehint_fonts(_ctx: Context, paths: str) -> None:
    """Remove problematic TrueType hinting from one or more WOFF2 fonts."""
    from fontTools.ttLib import TTFont
    from fontTools.ttLib.tables import ttProgram

    for path in shlex.split(paths):
        font = TTFont(path)
        glyph_table = font["glyf"]
        for name in font.getGlyphOrder():
            glyph = t.cast(t.Any, glyph_table[name])
            if hasattr(glyph, "program"):
                glyph.program = ttProgram.Program()
                glyph.program.fromBytecode(b"")

        for tag in ("fpgm", "prep", "cvt "):
            if tag in font:
                del font[tag]

        maxp = t.cast(t.Any, font["maxp"])
        maxp.maxZones = 0
        maxp.maxTwilightPoints = 0
        maxp.maxStorage = 0
        maxp.maxFunctionDefs = 0
        maxp.maxInstructionDefs = 0
        maxp.maxStackElements = 0
        maxp.maxSizeOfInstructions = 0

        if "gasp" in font:
            t.cast(t.Any, font["gasp"]).gaspRange = {0xFFFF: 0x0A}

        font.flavor = "woff2"
        font.save(path)
        cprint(f"Dehinted {path}", color="green")


@task()
def generate_eduv_models(
    c: Context,
    input_path: str,
    output_path: str = "",
    extra_args: str = "",
) -> None:
    """Generate EDU-V OpenAPI models into the scraper generated directory."""
    resolved_input_path = Path(input_path)
    resolved_output_path = Path(output_path) if output_path else default_eduv_output_path(input_path)

    if not resolved_input_path.is_file():
        raise FileNotFoundError(f"Input spec not found: {resolved_input_path}")

    resolved_output_path.parent.mkdir(parents=True, exist_ok=True)

    command_parts = [
        "uvenv",
        "run",
        "datamodel-code-generator",
        "--",
        "--input",
        str(resolved_input_path),
        "--input-file-type",
        "openapi",
        "--output",
        str(resolved_output_path),
        "--formatters",
        "builtin",
        "--disable-timestamp",
        "--target-python-version",
        "3.14",
        "--disable-future-imports",
        "--field-constraints",
        "--snake-case-field",
    ]
    if extra_args.strip():
        command_parts.extend(shlex.split(extra_args))

    c.run(shlex.join(command_parts))
    cprint(f"Successfully wrote EDU-V models to: {resolved_output_path}", "green")


@task(flags={"simple": ("simple", "s")})
def discover_publishers(c: Context, simple: bool = False) -> None:
    """Show Kennisnet publishers with their existing supplier import configuration."""
    result = py4web_call(c, "discover_eduv_publishers")
    publishers = result["publishers"]
    if simple:
        for publisher in publishers:
            print(f"{publisher['publisher']} ({publisher['version']})")
        return

    rows = [
        (
            publisher["publisher"],
            publisher["version"],
            ", ".join(publisher["suppliers"]) or "nee",
            "ja" if publisher["uses_eduv_import"] else "nee",
        )
        for publisher in publishers
    ]

    print(
        tabulate(
            rows, headers=("Uitgever", "Versie", "Bekende leverancier", "Edu-V import"), tablefmt="rounded_outline"
        )
    )
    version_counts = Counter(publisher["version"] for publisher in publishers)
    print("; ".join(f"{count} at {version}" for version, count in sorted(version_counts.items())))

    unknown_publishers = {publisher["publisher"] for publisher in publishers if not publisher["suppliers"]}
    if unknown_publishers:
        print(f"{len(unknown_publishers)} onbekende uitgevers. Importeer ze met: ew local.import-publishers")


@task()
def import_publishers(c: Context) -> None:
    """Create missing suppliers from Kennisnet's highest available Edu-V version."""
    result = py4web_call(c, "import_eduv_publishers")
    imported_publishers = result["imported_publishers"]
    print(f"{len(imported_publishers)} uitgevers geïmporteerd.")


@task()
def export_visions(c: Context, organisations: str, output: str = "") -> None:
    """Export the decision-process visions below the given comma-separated boards or schools to an Excel file."""
    organisation_names = [name.strip() for name in organisations.split(",") if name.strip()]
    if not organisation_names:
        raise Exit("Geef minstens één bestuur of school op, bijvoorbeeld: --organisations 'Naam1,Naam2'", code=1)

    result = py4web_call(c, "export_visions", args={"organisations": organisation_names})

    output_path = Path(output or f"visies-{dt.date.today().isoformat()}.xlsx")
    output_path.write_bytes(base64.b64decode(result["content"]))

    rows = [
        (
            organisation["organisation"],
            organisation["organisation_type"],
            organisation["processes"],
            organisation["theme_rows"],
        )
        for organisation in result["organisations"]
    ]
    print(tabulate(rows, headers=("Organisatie", "Type", "Processen", "Themaregels"), tablefmt="rounded_outline"))
    print(f"Geschreven naar {output_path.resolve()}")


def _setup_error_signals(hostname: str, is_dev: bool, use_default: bool) -> None:
    """Configure error-ticket delivery and its backend-specific settings."""
    error_signal_backend = edwh.check_env(
        key="ERROR_SIGNAL_BACKEND",
        default="mock" if is_dev else "ntfy",
        comment="Backend for stored error-ticket signals: mock, ntfy, or a future backend.",
        force_default=use_default,
    )
    edwh.check_env(
        key="ERROR_SIGNAL_QUEUE_PATH",
        default="/shared_cache/error_signals/pending",
        comment="Disk-backed queue for pending error-ticket signals.",
        force_default=use_default,
    )
    if error_signal_backend == "mock":
        edwh.check_env(
            key="ERROR_SIGNAL_MOCK_PATH",
            default="/shared_cache/error_signals/mock.jsonl",
            comment="JSONL output path for mock error-ticket signals.",
            force_default=use_default,
        )
    elif error_signal_backend == "ntfy":
        edwh.check_env(
            key="NTFY_ERROR_URL",
            default=f"EDWH-DEV-ERROR-{hostname}",
            comment="Ntfy.sh error channel, use a production-specific channel in production.",
            prefix="https://ntfy.sh/",
            force_default=use_default,
        )


@task()
def setup(c: Context) -> None:
    """Setup or update the ontwikkel_omgeving environment."""
    # Shared files use 660 so only the owner and microservices group can access
    # them; 2770 keeps directories private and passes that group to new files.
    print("Setting up/updating ontwikkel_omgeving ...")

    dotenv_path = Path(".env")
    if not dotenv_path.exists():
        dotenv_path.touch()

    # hostname for defaults
    hostname = os.getenv("HOSTNAME") or socket.gethostname()

    # Core env vars
    hosting_domain = edwh.check_env(
        key="HOSTINGDOMAIN",
        default="localhost",
        comment="Hostname like meteddie.nl; edwh.nl; localhost; robin.edwh.nl",
    )
    hosting_name = edwh.check_env(
        key="APPLICATION_NAME",
        default="catalogus",
        comment="Used for routing traefik. [www.]<applicationname>.<hostingdomain>, "
        "alongside py4web which is also registered.",
    )
    project = edwh.check_env(
        key="PROJECT",
        default=os.getcwd().rsplit("/", 1)[-1].replace(".", "-"),
        comment="Name of the current directory (used for docker and traefik prefixes/suffixes, "
        "to make containers unique)",
    )

    _state_of_development = edwh.check_env(
        key=STATE_OF_DEVELOPMENT_KEY,
        default="",
        comment="ontwikkel: ONT|test: TEST|acceptatie: ACC|productie: PRD",
        allowed_values=StateOfDevelopment.options(),
    )

    state_of_development = StateOfDevelopment.from_key(_state_of_development)

    internet_accessible = (
        edwh.check_env(
            key="INTERNET_ACCESSIBLE",
            default="1" if state_of_development.is_productie() else "0",
            comment="If local you may use default (unsafe) passwords, but not if it is publicly accessible",
            allowed_values=("0", "1"),
        )
        == "1"
    )

    edwh.check_env(
        key="CERTRESOLVER",
        default="letsencrypt" if internet_accessible else "default",
        comment="which certresolver to use - default|staging|letsencrypt. See reverse proxy setup for options",
        allowed_values=("default", "staging", "letsencrypt"),
    )

    if is_dev := state_of_development.is_ontwikkel():
        use_default = (
            edwh.check_env(
                key="ACCEPT_DEFAULTS",
                default="1",
                comment="Do you want to accept default (development) values for the rest of the env variables?",
                allowed_values=("1", "0"),
            )
            == "1"
        )
    else:
        use_default = False

    # Debug / replicas
    debug_mode = (
        edwh.check_env(
            key="PY4WEB_DEBUG_MODE",
            default="1" if is_dev else "0",
            comment="'1' in ontwikkeling, '0' in productie.",
            force_default=use_default,
        )
        == "1"
    )
    edwh.check_env(
        key="PY4WEB_REPLICAS",
        default="1" if debug_mode else "3",
        comment="Number of replicas for p4w. 1 in development, 3 in production.",
        force_default=use_default,
    )

    # Schema + secrets. SCHEMA_VERSION doubles as the cache build id: it is
    # folded into every cache key so entries from an earlier schema are not
    # served to newer code.
    edwh.set_env_value(dotenv_path, "SCHEMA_VERSION", edwh.tasks.calculate_schema_hash())

    # Caching
    cache_backend = edwh.check_env(
        key="CACHE_BACKEND",
        default="redis",
        comment=(
            "Cache storage: any comma-separated chain of redis, postgres, memory or none. "
            "'memory' is single-process only; a chain like 'redis,postgres' tries the fast "
            "store first and lets the durable one catch an outage."
        ),
        force_default=use_default,
    )
    cache_backends = {name.strip() for name in cache_backend.split(",")}

    if "redis" in cache_backends:
        edwh.check_env(
            key="REDIS_CACHE_DB",
            default="1",
            comment="Logical Redis database for the cache. Keep it off 0, where py4web stores sessions.",
            force_default=use_default,
        )

    # Request tracking, not gated on the cache backend: slow requests are worth
    # finding with or without a cache.
    route_stats_chain = edwh.check_env(
        key="ROUTE_STATS",
        default="redis" if is_dev else "applog",
        comment=(
            "Request tracking: any comma-separated chain of redis, applog or none. "
            "'redis' keeps the per-route counters behind the cache-candidates admin page; "
            "'applog' logs one event per request slower than ROUTE_STATS_SLOW_MS."
        ),
        force_default=use_default,
    )

    if "applog" in {name.strip().lower() for name in route_stats_chain.split(",")}:
        edwh.check_env(
            key="ROUTE_STATS_SLOW_MS",
            default="500",
            comment="Log a request to the applog once it takes longer than this, in milliseconds.",
            force_default=use_default,
        )

    edwh.check_env(
        key="PY4WEB_SUBDOMAIN",
        # todo: hoe heet de keuzemodule nou tegenwoordig? Voor nu draait ie op subdomein `wizard`
        default="wizard",
        comment="Op welk subdomein moet py4web (keuze visie webapp module canvas wizard) draaien?",
        force_default=use_default,
    )

    # applog keys
    for app in ("PY4WEB", "TOOLS"):
        edwh.check_env(
            key=f"{app}_APPLOG_ID",
            default=f"{app}_{hosting_domain.strip().replace('.', '_').upper()}",
            comment=f"{app} applog id, should be registered at applog when transferred over HTTPS.",
            force_default=use_default,
        )
        edwh.check_env(
            key=f"{app}_APPLOG_KEY",
            default=random.randbytes(32).hex(),  # noqa S311 : this is not a cryptographic purpose
            comment=f"{app} applog key, should be registered at applog when transferred over HTTPS.",
            force_default=use_default,
        )

    edwh.check_env(
        key="EMAIL_VERIFICATION_SEED",
        default=edwh.tasks.generate_password(c, silent=True),
        comment="Seed used for email verification code hashing.",
        force_default=use_default,
    )
    edwh.check_env(
        key="DEFAULT_FROM_ADDRESS",
        default=f"{hosting_name}@{hosting_domain}",
        comment="From address for various emails",
        force_default=use_default,
    )

    # Notifications
    _setup_error_signals(hostname, is_dev=is_dev, use_default=use_default)
    edwh.check_env(
        key="NTFY_WARNING_URL",
        default=f"EDWH-DEV-WARNING-{hostname}",
        comment="Ntfy.sh warning channel.",
        prefix="https://ntfy.sh/",
        force_default=use_default,
    )
    edwh.check_env(
        key="NTFY_SORT_URL",
        default=f"EDWH-DEV-SORTEERHOED-{hostname}",
        comment="Ntfy.sh sorteerhoed channel.",
        prefix="https://ntfy.sh/",
        force_default=use_default,
    )

    # Redis + Postgres
    edwh.check_env(
        key="REDIS_PASSWORD",
        default=secrets.token_urlsafe(32),
        comment="Password shared by Redis sessions, caches and replication",
        force_default=use_default,
    )
    edwh.check_env(
        key="REDIS_PORT",
        default=str(edwh.tasks.next_value(c, "REDIS_PORT", 6379)),
        comment="Port to host Redis on. Avoid collisions when using multiple projects, auto-discovered default",
        force_default=use_default,
    )
    postgres_username = edwh.check_env(
        key="POSTGRES_USERNAME",
        default="postgres",
        comment="Username to use with the postgres database",
        force_default=use_default,
    )
    postgres_password = edwh.check_env(
        key="POSTGRES_PASSWORD",
        default="password" if is_dev else edwh.tasks.generate_password(c, silent=True),
        comment="Password for pgpool/postgres to access the backend database",
        force_default=use_default,
    )
    pgpool_port = edwh.check_env(
        key="PGPOOL_PORT",
        default=str(edwh.tasks.next_value(c, "PGPOOL_PORT", 5432)),
        comment="Port to host pgpool on. Avoid collisions when using multiple projects, auto-discovered default",
        force_default=use_default,
    )
    postgres_database = edwh.check_env(
        key="POSTGRES_DATABASE",
        default="backend",
        comment="Name of the database for the backend database",
        force_default=use_default,
    )

    edwh.check_env(
        key="INSIDE_DOCKER_POSTGRES_URI",
        default=f"postgres://{postgres_username}:{postgres_password}@pgpool:5432/{postgres_database}",
        comment="The pydal compatible URI used to connect to the database, WITHIN the docker environment",
        force_default=use_default,
    )
    edwh.check_env(
        key="OUTSIDE_DOCKER_POSTGRES_URI",
        default=f"postgres://{postgres_username}:{postgres_password}@127.0.0.1:{pgpool_port}/{postgres_database}",
        comment="The pydal compatible URI used to connect to the database, OUTSIDE the docker environment",
        force_default=use_default,
    )
    edwh.check_env(
        key="INSIDE_DOCKER_PG_DUMP_URI",
        default=f"postgres://{postgres_username}:{postgres_password}@pg-0:5432/{postgres_database}",
        comment="The pydal compatible URI used for pg_dump inside docker",
        force_default=use_default,
    )
    edwh.check_env(
        key="SUPERSET_DB_USER",
        default="superset_readonly",
        comment="Read-only PostgreSQL username used by Superset.",
        force_default=use_default,
    )
    edwh.check_env(
        key="SUPERSET_DB_PASSWORD",
        default=edwh.tasks.generate_password(c, silent=True),
        comment="Password for the Superset read-only PostgreSQL user.",
        force_default=use_default,
    )

    edwh.check_env(
        key="PGSTATS_PORT",
        default=str(edwh.tasks.next_value(c, "PGSTATS_PORT", 4000)),
        comment="Port to host pgstats exporter on. Avoid collisions when using multiple projects.",
        force_default=use_default,
    )

    # Object storage
    edwh.check_env(
        key="B2_ATTACHMENTS_BUCKETNAME",
        default="nl-edwh-onix-prd",
        comment="Backblaze B2 bucket to store attachments",
        force_default=use_default,
    )
    edwh.check_env(
        key="B2_ATTACHMENTS_KEYID",
        default="0030834038a6da40000000018" if not use_default else "",
        comment="Keyid of the Backblaze b2",
        force_default=use_default,
    )
    edwh.check_env(
        key="B2_ATTACHMENTS_KEY",
        default="K00xxxxxxxxxxxxxxxxxxxxxxxNMs" if not use_default else "",
        comment="Secret key for given backblaze account",
        force_default=use_default,
    )

    edwh.check_env(
        key="B2_HASH_SALT",
        default="Haziness...Unmade",
        comment="Salt to make unique+reproducible prefix for filenames.",
        force_default=use_default,
    )

    # Mailgun
    edwh.check_env(
        key="MAILGUN_DOMAIN",
        default="mg.edwh.nl",
        comment="Mailgun url to send email, used to craft https://api.mailgun.net/v3/MAILGUN_DOMAIN/messages",
        force_default=use_default,
    )
    edwh.check_env(
        key="MAILGUN_API_KEY",
        default="bd1xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx31a",
        comment="Mailgun API authentication",
        force_default=use_default,
    )
    edwh.check_env(
        key="MAILGUN_NEXT_RETRY_DELAY_EXPRESSION",
        default="10",
        comment="Mailgun retry backoff expression, '10' for dev, '1.7**retries' in production",
        force_default=use_default,
    )
    edwh.check_env(
        key="MAILGUN_MAX_RETRIES",
        default="15",
        comment="Max retries per Mailgun job, 100 for dev, 20 in production",
        force_default=use_default,
    )

    # Upload retry settings
    edwh.check_env(
        key="UPLOAD_MAX_RETRIES",
        default="100",
        comment="Max retries per upload job, 100 in dev, maybe more in production",
        force_default=use_default,
    )
    edwh.check_env(
        key="UPLOAD_NEXT_RETRY_DELAY_EXPRESSION",
        default="1.3**retries",
        comment="Exponential backoff for uploads, '1.3**retries' in dev",
        force_default=use_default,
    )

    # Docker tag
    edwh.check_env(
        key="DOCKER_TAG",
        default=f"{project}_latest",
        comment="'latest' in ontwikkeling, 'PRD' in productie.",
        force_default=use_default,
    )

    # Extra sync/export (from second setup)
    # setup_sync(c)

    # Misc
    edwh.check_env(
        key="EDDIE_EMAIL",
        default="eddie@edwh.nl",
        comment="Email address of the Eddie shared inbox for notifications. "
        "Use your own in development or eddie@educationwarehouse.nl in production.",
        force_default=use_default,
    )

    edwh.check_env(
        key="PGQ_WORKERS",
        default="3",
        comment="Amount of pgq workers. Please use at least 3!",
        force_default=use_default,
    )

    if is_dev:
        edwh.check_env(
            key="PY4WEB_RESTART_SECRET",
            default=edwh.tasks.generate_password(c, silent=True),
            comment="(dev only) Token for /restart/<secret>",
            force_default=use_default,
        )

    edwh.check_env(
        key="PY4WEB_SESSION_SECRET",
        default=str(uuid.uuid4()),
        comment="Session gid for py4web",
        force_default=use_default,
    )

    if is_dev:
        edwh.check_env(
            key="AUTO_APPROVE_AND_LOGIN_AFTER_REGISTRATION",
            default="0",
            comment="Automatically approve and log in newly registered accounts (development only).",
            allowed_values=("0", "1"),
            force_default=use_default,
        )

    entree_enabled = (
        edwh.check_env(
            key="ENTREE_ENABLED",
            default="0" if state_of_development.is_acceptatie() else "1",
            comment="Allow login through Kennisnet Entree? Off by default on acceptance installs, "
            "which are invitation-only.",
            allowed_values=("1", "0"),
            force_default=use_default,
        )
        == "1"
    )
    if entree_enabled:
        edwh.check_env(
            key="ENTREE_CLIENT_ENDPOINT",
            default="oidcng.entree.kennisnet.nl"
            if state_of_development.is_productie()
            else "oidcng.entree-s.kennisnet.nl",
            comment="Kennisnet Entree OIDC endpoint "
            "(oidcng.entree.kennisnet.nl for production, oidcng.entree-s.kennisnet.nl for development).",
            force_default=use_default,
        )
        edwh.check_env(
            key="ENTREE_CLIENT_ID",
            default="",
            comment="Kennisnet Entree Client ID for OIDC authentication.",
        )
        edwh.check_env(
            key="ENTREE_CLIENT_SECRET",
            default="",
            comment="Kennisnet Entree Client Secret for OIDC authentication.",
        )

    setup_migrate_seed(c, use_default=use_default)
    setup_testing_snapshot(c, use_default=use_default)

    # setup_grist(c, use_default=use_default)
    setup_py4web_password(c, use_default=use_default)

    setup_smtp(c, dotenv_path, sod=str(state_of_development))
    setup_ai(c, state_of_development, use_default=use_default)
    setup_install_profile(c, state_of_development, use_default=use_default)
    setup_image_storage(c, state_of_development, use_default=use_default)
    uptimerobot_autoadd(c)

    # Permissions and setup
    print("Setting file and directory permissions")
    edwh.tasks.set_permissions(c, "migrate/data", filepermissions=660, directorypermissions=2770)
    edwh.tasks.set_permissions(c, "migrate/flags", filepermissions=660, directorypermissions=770)
    edwh.tasks.set_permissions(c, "py4web/apps")
    edwh.tasks.set_permissions(c, "shared_code/generated")
    edwh.tasks.set_permissions(c, "shared_cache", filepermissions=660, directorypermissions=2770)
    edwh.tasks.set_permissions(c, "shared_applog", filepermissions=660, directorypermissions=2770)
    edwh.tasks.set_permissions(c, "shared_user_storage", filepermissions=660, directorypermissions=2770)

    generate_jwt_key(c)

    setup_eduv(c, is_dev=is_dev, use_default=use_default)
    bundler_build(c)

    print("Use `edwh up` to start docker containers.")
    print("Use `edwh types.generate` to build derived types.")


@task()
def queue_pgq(ctx: Context, entrypoint: str, payload: str = "{}", container: str = "pgq-scrapers") -> None:
    """Enqueue an entrypoint with optional payload in the pgq job system."""
    ctx.run(f"{DOCKER_COMPOSE} exec -T {container} pgskewer enqueue {shlex.quote(entrypoint)} {shlex.quote(payload)}")


@task()
def bench_html_parsers(ctx: Context, blocks: int = 1000, repeat: int = 3, verbose: bool = False) -> None:
    """Compare HTML parser speed and selected HTML5 behavior in the py4web image."""
    if not 1 <= blocks <= 3000 or not 1 <= repeat <= 10:
        raise ValueError("blocks must be 1..3000 and repeat must be 1..10")

    command_result = ctx.run(
        f"{DOCKER_COMPOSE} run --rm --no-deps py4web "
        f"python3 benchmarks/html_parsers.py --blocks {blocks} --repeat {repeat}",
        hide=True,
    )
    benchmark = json.loads(command_result.stdout)
    results = sorted(
        benchmark["results"],
        key=lambda result: (
            result["error"] is not None,
            -sum(check["passed"] for check in result["checks"]),
            result["median_ms"] if result["median_ms"] is not None else float("inf"),
        ),
    )
    rows = []
    for result in results:
        checks = result["checks"]
        rows.append(
            (
                result["parser"],
                f"{result['median_ms']:.1f}" if result["median_ms"] is not None else "ERROR",
                f"{sum(check['passed'] for check in checks)}/{len(checks)}" if checks else "—",
            ),
        )

    print(f"Generated HTML: {benchmark['html_bytes']:,} bytes, {benchmark['blocks']} articles")
    print(f"Median of {benchmark['repeat']} parse-only runs; all results use Beautiful Soup trees.\n")
    print(tabulate(rows, headers=("Parser", "Median ms", "HTML5 checks"), tablefmt="github"))

    if verbose:
        for result in results:
            print(f"\n{result['parser']}:")
            if result["error"]:
                print(f"  ERROR: {result['error']}")
            for check in result["checks"]:
                print(f"  {'PASS' if check['passed'] else 'FAIL'}  {check['name']}")


def find_ty() -> str:
    """Use ty's own logic to find the required binary."""
    from ty import __main__ as ty

    return ty.find_ty_bin()


def lint_ruff_fmt(ctx: Context, mode: OutputMode = "cli") -> bool:
    """Run Ruff import and format checks."""
    ruff = edwh.tasks.find_ruff()
    ruff_imports_success = run_command_with_output(ctx, f"{ruff} check . --quiet --select I", mode=mode, tool="isort")
    ruff_format_success = run_command_with_output(ctx, f"{ruff} format . --check", mode=mode, tool="ruff (fmt)")
    return ruff_imports_success and ruff_format_success


def ensure_bun(ctx: Context) -> str | None:
    """Return the Bun executable, installing it with Bun's official installer when needed."""
    if bunx := shutil.which("bunx"):
        return bunx

    bunx = Path.home() / ".bun" / "bin" / "bunx"
    if bunx.is_file():
        return str(bunx)

    cprint("Installing Bun", color="yellow")
    installer = ctx.run("curl -fsSL https://bun.com/install | bash", pty=True, warn=True)
    if installer.failed or not bunx.is_file():
        cprint("Unable to install Bun", color="red")
        return None

    return str(bunx)


def lint_tsc(ctx: Context, mode: OutputMode = "cli") -> bool:
    """Run TypeScript type checks."""
    if not (bunx := ensure_bun(ctx)):
        return False
    return run_command_with_output(
        ctx, shlex.join((bunx, "--package", "typescript", "tsc", "--noEmit")), mode=mode, tool="tsc"
    )


def lint_prettier(ctx: Context, mode: OutputMode = "cli") -> bool:
    """Check that the files formatted by `edwh fmt` are Prettier-formatted."""
    if not (bunx := ensure_bun(ctx)):
        return False

    return run_command_with_output(
        ctx, f"{shlex.quote(bunx)} prettier --check --log-level warn {PRETTIER_PATTERNS}", mode=mode, tool="prettier"
    )


def lint_fixmes(ctx: Context, mode: OutputMode = "cli") -> bool:
    """Fail when source comments contain FIXME markers."""
    return run_command_with_output(
        ctx,
        (
            "! git grep -n -i -E '(^|[[:space:]])(#|//|/\\*|\\*|<!--)[[:space:]]*.*\\<FIXME\\>' "
            "-- '*.py' '*.js' '*.jsx' '*.ts' '*.html'"
        ),
        mode=mode,
        tool="fixme",
    )


@task()
def fmt_prettier(ctx: Context) -> bool | None:
    """Format JavaScript, TypeScript, application SCSS, and Markdown files with Prettier."""
    if bunx := ensure_bun(ctx):
        return edwh.tasks.run_pty_ok(ctx, bunx, f"prettier --write {PRETTIER_PATTERNS} > /dev/null")
    else:
        return None


@task()
def fmt(ctx: Context) -> None:
    """Format JavaScript, TypeScript, application SCSS, and Markdown files with Prettier."""
    color = "green" if fmt_prettier(ctx) else "red"
    cprint("⬤ prettier", color=color)


@task()
def lint(ctx: Context) -> LintOutput:
    """Extend `edwh lint` with Ruff, Ty, and TypeScript checks."""
    result = ctx["result"]
    mode: OutputMode = result["mode"]

    success = dict(result["results"]) | {
        "formatting (ruff, prettier)": all((lint_ruff_fmt(ctx, mode=mode), lint_prettier(ctx, mode=mode))),
        "type checking (tsc)": lint_tsc(ctx, mode=mode),
        "fixme": lint_fixmes(ctx, mode=mode),
        "custom rules": run_command_with_output(ctx, "edwh linting.custom", mode=mode, tool="custom rules"),
    }

    return {"mode": mode, "results": success}


def build_rsync_command(source: Path, test: bool = False, files: bool = False) -> str:
    """Create the `rsync` command for the requested params."""
    public_target = os.getenv("PUBLIC_TARGET", "")
    private_apps = os.getenv("PRIVATE_APPS", "")
    target = pathlib.Path(__file__).parent.parent.resolve() / public_target
    exclude = "--exclude .git/ "

    if not public_target:
        target = pathlib.Path(__file__).parent.parent.resolve() / "openkeuzecatalogus"

    for app in private_apps.split(","):
        exclude += f"--exclude py4web/apps/{app} "

    params = "-rn" if test else "-r"
    params += "v" if files else ""

    return f"rsync {params} {exclude} --filter=':- .gitignore'  {source}/ {target}"


@task()
def prepare_public(c: Context, test: bool = False, files: bool = False) -> None:
    """Prepares local repo for public release.

    Args:
        c: Invoke context.
        test: Enable dry-run mode (execute steps without changing files).
        files: Show all copied files in command output.

    """
    source = pathlib.Path(__file__).parent.resolve()
    dotenv_path = source / ".env"
    load_dotenv(dotenv_path=dotenv_path)

    rsync = build_rsync_command(source, test=test, files=files)
    c.run(rsync)
