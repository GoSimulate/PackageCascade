from collections.abc import Iterator
from contextlib import contextmanager
import os
from pathlib import Path
import subprocess


@contextmanager
def signing_command(directory: Path) -> Iterator[list[str]]:
    certificate = directory / "signing fixture.pfx"
    environment = os.environ | {"SIGNING_FIXTURE_PFX": str(certificate)}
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
        "$store = [System.Security.Cryptography.X509Certificates.X509Store]::new('Root', 'CurrentUser'); "
        "try { $store.Open('ReadWrite'); $store.Add($certificate) } finally { $store.Dispose() }; "
        "$certificate.Thumbprint "
        "} catch { "
        "Remove-Item ('Cert:\\CurrentUser\\My\\' + $certificate.Thumbprint) -ErrorAction SilentlyContinue; "
        "Remove-Item ('Cert:\\CurrentUser\\Root\\' + $certificate.Thumbprint) -ErrorAction SilentlyContinue; throw }",
    ], env=environment, check=True, capture_output=True, text=True)
    thumbprint = result.stdout.strip()
    try:
        yield ["dotnet", "nuget", "sign", "--certificate-path", str(certificate),
               "--certificate-password", "fixture-password", "--hash-algorithm", "SHA256"]
    finally:
        subprocess.run([
            "pwsh", "-NoProfile", "-NonInteractive", "-Command",
            "$ErrorActionPreference = 'Stop'; "
            "foreach ($store in @('My', 'Root')) { "
            "Remove-Item ('Cert:\\CurrentUser\\' + $store + '\\' + $env:SIGNING_FIXTURE_THUMBPRINT) }",
        ], env=environment | {"SIGNING_FIXTURE_THUMBPRINT": thumbprint}, check=True)
        certificate.unlink(missing_ok=True)
