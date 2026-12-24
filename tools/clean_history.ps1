# Remove the store and dataset pictures from the WHOLE Git history (every old version), then
# replace GitHub's history with the cleaned one.
#
#   cd C:\roomvision
#   powershell -ExecutionPolicy Bypass -File tools\clean_history.ps1
#
# What it removes from every commit (your files on this laptop are kept):
#   data/ade_rooms/                        ADE20K images (research-only dataset)
#   experiments/placement_test/input/      Vega and Domus sofa photos, room photos
#   experiments/placement_test/output/     pictures made from them
#   (and the same two folders under the old duplicate roomvision/ folder)
# Code, tests and the app icons stay.
#
# Afterwards Mariam and Selina must update their copies (see the end of this script).
# Tested on a copy of the GitHub repository: 8 commits kept, 0 pictures left, 104.5 MB -> 0.26 MB.

$ErrorActionPreference = "Stop"
$Paths = "data/ade_rooms experiments/placement_test/input experiments/placement_test/output " +
         "roomvision/experiments/placement_test/input roomvision/experiments/placement_test/output"

function Step($text) { Write-Host "`n== $text" -ForegroundColor Cyan }
function RunGit { & git.exe @args; if ($LASTEXITCODE -ne 0) { throw "git $($args -join ' ') failed" } }
function Mirror($from, $to) {   # robocopy: copies a folder exactly, also into an existing one
    robocopy $from $to /E /NFL /NDL /NJH /NJS /NP | Out-Null
    if ($LASTEXITCODE -ge 8) { throw "copying $from failed (robocopy $LASTEXITCODE)" }
    $global:LASTEXITCODE = 0
}

Set-Location (Split-Path $PSScriptRoot -Parent)
if (-not (Test-Path .git)) { throw "Run this from the roomvision folder (the one with .git)." }

Step "1/6 Checking the repository"
RunGit checkout -q main
if (git status --porcelain --untracked-files=no) { throw "You have uncommitted changes. Commit or undo them first, then run this again." }
RunGit pull -q --ff-only origin main
$before = (git count-objects -vH | Select-String "size-pack").ToString()
Write-Host "   main is up to date with GitHub ($before)"

Step "2/6 Backing up your local copies of the pictures (outside the repository)"
$backup = Join-Path (Split-Path (Get-Location) -Parent) ("roomvision_pictures_backup_" + (Get-Date -Format "yyyyMMdd_HHmm"))
$Local = "data/ade_rooms", "experiments/placement_test/input", "experiments/placement_test/output"
foreach ($p in $Local) {
    if (Test-Path $p) {
        Mirror $p (Join-Path $backup $p)
        Write-Host "   $p -> $(Join-Path $backup $p)"
    }
}

Step "3/6 Removing the pictures from every commit"
$env:FILTER_BRANCH_SQUELCH_WARNING = "1"
RunGit filter-branch --force --prune-empty --index-filter "git rm -r -q --cached --ignore-unmatch $Paths" -- main

Step "4/6 Throwing away the old copies inside .git"
git for-each-ref --format="%(refname)" refs/original/ | ForEach-Object { RunGit update-ref -d $_ }
RunGit reflog expire --expire=now --all
RunGit gc -q --prune=now
$left = (git log --all --name-only --pretty=format: | Select-String -Pattern "ade_rooms/|placement_test/(input|output)/").Count
if ($left -gt 0) { throw "$left picture paths are still in the history; nothing was sent to GitHub." }
$after = (git count-objects -vH | Select-String "size-pack").ToString()
Write-Host "   no pictures left in the history ($before -> $after)"

Step "5/6 Putting your local pictures back (they stay on this laptop, outside Git)"
foreach ($p in $Local) {
    if (Test-Path (Join-Path $backup $p)) { Mirror (Join-Path $backup $p) $p; Write-Host "   $p restored" }
}
if (Test-Path $backup) { Write-Host "   (the backup is also kept in $backup)" }
if (-not (Select-String -Path .gitignore -Pattern "^experiments/placement_test/(input|output)/" -Quiet)) {
    Add-Content .gitignore "`n# store and dataset pictures: local only`nexperiments/placement_test/input/`nexperiments/placement_test/output/"
    RunGit add .gitignore
    RunGit commit -q -m "Keep experiment pictures out of Git"
}

Step "6/6 Replacing GitHub's history"
Write-Host "   This rewrites GitHub's history for everyone. Type YES to send it, anything else to stop."
if ((Read-Host "   ") -ne "YES") {
    Write-Host "   Stopped. Nothing was sent. To undo the local change: git fetch; git reset --hard origin/main"
    exit 0
}
RunGit push --force origin main
Write-Host @"

Done. GitHub now has the history without the pictures; Render redeploys by itself.

Tell Mariam and Selina to update their copies. The reset deletes their local copy of the
ADE20K pictures, so the first and last lines keep it:
    cd C:\roomvision
    robocopy data\ade_rooms ..\ade_rooms_backup /E
    git fetch origin
    git reset --hard origin/main
    robocopy ..\ade_rooms_backup data\ade_rooms /E
(If they have work that is not pushed yet: copy those files somewhere first.)

Note: GitHub may still show an old commit to someone who has its exact link for a while.
To have those cached copies removed too: https://support.github.com -> "Remove sensitive data".
"@ -ForegroundColor Green
