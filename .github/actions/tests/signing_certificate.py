from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess


@contextmanager
def signing_command(directory: Path) -> Iterator[list[str]]:
    certificate = directory / "signing fixture.pfx"
    environment = os.environ | {"SIGNING_FIXTURE_PFX": str(certificate)}
    print("Creating the temporary Windows signing certificate and trust entry.", flush=True)
    # CurrentUser root-store changes can display a blocking consent dialog.
    result = subprocess.run([
        "pwsh", "-NoProfile", "-NonInteractive", "-Command",
        "$ErrorActionPreference = 'Stop'; "
        "$certificate = New-SelfSignedCertificate -Subject 'CN=PackageCascade signing fixture' "
        "-Type CodeSigningCert -CertStoreLocation Cert:\\CurrentUser\\My "
        "-KeyAlgorithm RSA -KeyLength 2048 -HashAlgorithm SHA256 -KeyExportPolicy Exportable "
        "-NotAfter (Get-Date).AddHours(1); "
        "try { "
        "$password = ConvertTo-SecureString 'fixture-password' -AsPlainText -Force; "
        "Export-PfxCertificate -Cert $certificate -FilePath $env:SIGNING_FIXTURE_PFX -Password $password > $null; "
        "$store = [System.Security.Cryptography.X509Certificates.X509Store]::new('Root', 'LocalMachine'); "
        "try { $store.Open('ReadWrite'); $store.Add($certificate) } finally { $store.Dispose() }; "
        "$certificate.Thumbprint "
        "} catch { "
        "Remove-Item ('Cert:\\CurrentUser\\My\\' + $certificate.Thumbprint) -ErrorAction SilentlyContinue; "
        "Remove-Item ('Cert:\\LocalMachine\\Root\\' + $certificate.Thumbprint) -ErrorAction SilentlyContinue; throw }",
    ], env=environment, check=True, stdout=subprocess.PIPE, text=True, timeout=60)
    thumbprint = result.stdout.strip()
    try:
        yield ["dotnet", "nuget", "sign", "--certificate-path", str(certificate),
               "--certificate-password", "fixture-password", "--hash-algorithm", "SHA256"]
    finally:
        print("Removing the temporary Windows signing certificate and trust entry.", flush=True)
        subprocess.run([
            "pwsh", "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference = 'Stop'; "
            "Remove-Item ('Cert:\\CurrentUser\\My\\' + $env:SIGNING_FIXTURE_THUMBPRINT); "
            "Remove-Item ('Cert:\\LocalMachine\\Root\\' + $env:SIGNING_FIXTURE_THUMBPRINT)",
        ], env=environment | {"SIGNING_FIXTURE_THUMBPRINT": thumbprint}, check=True, timeout=30)
        certificate.unlink(missing_ok=True)
