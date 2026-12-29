<#
.SYNOPSIS
Push canonical C:\PythonN master to bare backup repo U:\PythonN_canonical.git
and update U:\PythonN's local 'canonical-master' ref without touching U:\PythonN's working tree.
#>
$ErrorActionPreference = "Stop"

$CanonicalRepo = "C:\PythonN"
$BareBackup = "U:\PythonN_canonical.git"
$LegacyMirror = "U:\PythonN"

if (-not (Test-Path $BareBackup)) {
    Write-Host "Creating bare backup repository at $BareBackup..."
    git init --bare $BareBackup
    if ($LASTEXITCODE -ne 0) { throw "Failed to initialize bare repo $BareBackup" }
}

$remotes = git -C $CanonicalRepo remote
if ($remotes -notcontains "nas-backup") {
    git -C $CanonicalRepo remote add nas-backup $BareBackup
} else {
    git -C $CanonicalRepo remote set-url nas-backup $BareBackup
}

Write-Host "Pushing canonical master -> nas-backup ($BareBackup)..."
git -C $CanonicalRepo push nas-backup master:master
if ($LASTEXITCODE -ne 0) { throw "Failed pushing master to $BareBackup" }

if (Test-Path $LegacyMirror) {
    $uRemotes = git -C $LegacyMirror remote
    if ($uRemotes -notcontains "canonical") {
        git -C $LegacyMirror remote add canonical $BareBackup
    } else {
        git -C $LegacyMirror remote set-url canonical $BareBackup
    }
    Write-Host "Fetching canonical/master -> U:\PythonN branch 'canonical-master' (working tree untouched)..."
    git -C $LegacyMirror fetch canonical master:canonical-master --force
    if ($LASTEXITCODE -ne 0) { throw "Failed fetching canonical-master into $LegacyMirror" }
}

Write-Host "Backup sync complete."
Write-Host "  C:\PythonN master          : $(git -C $CanonicalRepo rev-parse --short master)"
Write-Host "  U:\PythonN_canonical master: $(git -C $BareBackup rev-parse --short master)"
if (Test-Path $LegacyMirror) {
    Write-Host "  U:\PythonN canonical-master: $(git -C $LegacyMirror rev-parse --short canonical-master)"
}
