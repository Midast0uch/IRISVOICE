# Store the agent's GitHub token for Midast0uch/IRISVOICE-agent ONLY (self-heal step 3, 2026-12-02).
#
# The owner runs this once. The token is typed into a hidden prompt here and goes straight to Windows Credential
# Manager through git - it is never printed, never written to a file, never sent to a chat. Git uses it ONLY for the
# address of the agent repository (credential.<url>.useHttpPath), so the owner's own pushes to IRISVOICE keep using
# the owner's own login, and the agent's pushes can only reach IRISVOICE-agent (the token can write nothing else).
#
#   powershell -ExecutionPolicy Bypass -File scripts\set_agent_token.ps1
$ErrorActionPreference = "Stop"
$repo = Split-Path -Parent $PSScriptRoot
$url = "https://github.com/Midast0uch/IRISVOICE-agent.git"

$secure = Read-Host -AsSecureString "Paste the fine-grained token for IRISVOICE-agent (input is hidden)"
$bstr = [Runtime.InteropServices.Marshal]::SecureStringToBSTR($secure)
try {
    $token = [Runtime.InteropServices.Marshal]::PtrToStringBSTR($bstr)
} finally {
    [Runtime.InteropServices.Marshal]::ZeroFreeBSTR($bstr)
}
if (-not $token -or $token.Length -lt 20) { Write-Host "No token entered - nothing stored."; exit 1 }

# Only the agent repository's address uses a path-specific credential; every other github.com address is unchanged.
git -C $repo config "credential.$url.useHttpPath" true
git -C $repo config "credential.$url.username" "Midast0uch"

$input_lines = "protocol=https`nhost=github.com`npath=Midast0uch/IRISVOICE-agent.git`nusername=Midast0uch`npassword=$token`n`n"
$input_lines | git -C $repo credential approve
$token = $null
$input_lines = $null

# Check it works without showing anything secret: list the agent repository's branches (an empty repository is fine).
git -C $repo ls-remote agent *> $null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Stored. git can reach IRISVOICE-agent with the agent token."
} else {
    Write-Host "Stored, but git could not reach IRISVOICE-agent - check the token's repository access (exit $LASTEXITCODE)."
}
