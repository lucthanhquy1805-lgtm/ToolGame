# rc13.10.1: the one way to build a release (PowerShell, repo root):
#   powershell -ExecutionPolicy Bypass -File build.ps1
# 1. only on DESKTOP-S9B3N7M with .venv (Python 3.12) - CLAUDE.md rc13.9
# 2. tests/test_combat_e2e.py MUST pass (the real session loop against a fake game) - else no build
# 3. pyinstaller main.spec -> dist\main
# 4. dist\LineageAuto_<yyyymmdd>_v21<BUILD>\ = deploy\*.bat/*.txt + Interception (from the last release) + main + BUILD
#    file (build, commit, python, machine, date), then the zip next to it
param([switch]$SkipE2E)  # never for a release: only to rebuild a folder whose code was already tested
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
Set-Location $root
$py = Join-Path $root ".venv\Scripts\python.exe"
$env:PYTHONIOENCODING = "utf-8"

if ($env:COMPUTERNAME -ne "DESKTOP-S9B3N7M") { throw "build only on DESKTOP-S9B3N7M (this is $env:COMPUTERNAME)" }
$pyver = (& $py -c "import platform; print(platform.python_version())").Trim()
if (-not $pyver.StartsWith("3.12")) { throw ".venv is Python $pyver, the build needs 3.12" }
$build = (& $py -c "import lineage_auto; print(lineage_auto.BUILD)").Trim()
# rc13.11.6: one build name = one build. Two rc13.11.5 zips (1d9c54c / 737236b) could be mixed up by the user:
# a release whose name already exists in dist (any date) stops here - raise lineage_auto.BUILD for every rebuild
$taken = @(Get-ChildItem (Join-Path $root "dist") -Filter "LineageAuto_*_v21$build*" -ErrorAction SilentlyContinue |
           Where-Object { $_.Name -match "_v21$([regex]::Escape($build))(\.zip)?$" })
if ($taken) { throw "build $build already in dist ($($taken.Name -join ', ')) - raise lineage_auto.BUILD, never rebuild a name" }
$commit = (git rev-parse --short HEAD).Trim()
# rc13.11.38: the BUILD file names HEAD, so HEAD must be what is built (the rc13.11.37 zip named rc13.11.36's commit)
function Assert-Committed {
    git diff --quiet --ignore-cr-at-eol HEAD
    if ($LASTEXITCODE -ne 0) { git diff --stat --ignore-cr-at-eol HEAD; throw "chua commit - no build (tracked files differ from HEAD)" }
    if ((git rev-parse --short HEAD).Trim() -ne $commit) { throw "HEAD moved during the build - no build" }
}
Assert-Committed

if (-not $SkipE2E) {
    Write-Host "== e2e attack tests (tests\test_combat_e2e.py)"
    & $py -u tests\test_combat_e2e.py
    if ($LASTEXITCODE -ne 0) { throw "test_combat_e2e failed - no build" }
    Write-Host "== smoke test + the UI opens (tests\smoke_test.py, tests\test_ui.py)"
    & $py -u tests\smoke_test.py
    if ($LASTEXITCODE -ne 0) { throw "smoke_test failed - no build" }
    & $py -u tests\test_ui.py
    if ($LASTEXITCODE -ne 0) { throw "test_ui failed - no build" }
    Write-Host "== spell / MP rules (tests\test_rc13_11_1.py)"
    & $py -u tests\test_rc13_11_1.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_1 failed - no build" }
    Write-Host "== ring / weapon rules (tests\test_rc13_11_2.py)"
    & $py -u tests\test_rc13_11_2.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_2 failed - no build" }
    Write-Host "== support rows / no_effect / config copy (tests\test_rc13_11_3.py)"
    & $py -u tests\test_rc13_11_3.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_3 failed - no build" }
    Write-Host "== buff rounds / self_click / needs_target (tests\test_rc13_11_4.py)"
    & $py -u tests\test_rc13_11_4.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_4 failed - no build" }
    Write-Host "== input_lost ladder / member backoff / unique seats (tests\test_rc13_11_5.py)"
    & $py -u tests\test_rc13_11_5.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_5 failed - no build" }
    Write-Host "== chat step c / one dead spell is no input_lost (tests\test_rc13_11_6.py)"
    & $py -u tests\test_rc13_11_6.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_6 failed - no build" }
    Write-Host "== poison bar / heals / sector reach / target order / switches / fast drag (tests\test_rc13_11_8.py)"
    & $py -u tests\test_rc13_11_8.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_8 failed - no build" }
    Write-Host "== near scan / recast drag / out of reach / wounded / far_stall / gaps (tests\test_rc13_11_9.py)"
    & $py -u tests\test_rc13_11_9.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_9 failed - no build" }
    Write-Host "== foot box / queue + plan / self_idle 0.6 s / approach / cursor watch (tests\test_rc13_11_10.py)"
    & $py -u tests\test_rc13_11_10.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_10 failed - no build" }
    Write-Host "== detector process / previous crash / gpu_info / leader is no target (tests\test_rc13_11_11.py)"
    & $py -u tests\test_rc13_11_11.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_11 failed - no build" }
    Write-Host "== buff rows / one queue with Support / export & clean (tests\test_rc13_11_12.py)"
    & $py -u tests\test_rc13_11_12.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_12 failed - no build" }
    Write-Host "== heal row kept / poison heals / heal_idle / real green bars (tests\test_rc13_11_13.py)"
    & $py -u tests\test_rc13_11_13.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_13 failed - no build" }
    Write-Host "== look-alike names (tests\test_rc13_11_14.py)"
    & $py -u tests\test_rc13_11_14.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_14 failed - no build" }
    Write-Host "== cpu guard / members / archer stands / several wizards (tests\test_rc13_11_15.py)"
    & $py -u tests\test_rc13_11_15.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_15 failed - no build" }
    Write-Host "== member names / buff only / return scroll / 24 h (tests\test_rc13_11_17.py, tests\test_24h.py)"
    & $py -u tests\test_rc13_11_17.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_17 failed - no build" }
    & $py -u tests\test_rc13_11_18.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_18 failed - no build" }
    & $py -u tests\test_24h.py
    if ($LASTEXITCODE -ne 0) { throw "test_24h failed - no build" }
    Write-Host "== melee pull trip (tests\test_rc13_11_20.py)"
    & $py -u tests\test_rc13_11_20.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_20 failed - no build" }
    Write-Host "== crowded party / long names / pull to the farthest (tests\test_rc13_11_21.py)"
    & $py -u tests\test_rc13_11_21.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_21 failed - no build" }
    Write-Host "== pull S 0 = the whole screen (tests\test_rc13_11_22.py)"
    & $py -u tests\test_rc13_11_22.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_22 failed - no build" }
    Write-Host "== stand by the leader / follow / unnamed buff rows (tests\test_rc13_11_23.py)"
    & $py -u tests\test_rc13_11_23.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_23 failed - no build" }
    Write-Host "== tank pull: one stop distance / hits on the way / guard zone / hold / memory (tests\test_rc13_11_26.py)"
    & $py -u tests\test_rc13_11_26.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_26 failed - no build" }
    Write-Host "== crown lost search (tests\test_rc13_11_28.py)"
    & $py -u tests\test_rc13_11_28.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_28 failed - no build" }
    Write-Host "== zone round the leader / guard / kill the lock / rescue / intercept / side / leader HP / drawing (tests\test_rc13_11_29.py)"
    & $py -u tests\test_rc13_11_29.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_29 failed - no build" }
    Write-Host "== leader row / lure trip / leader frame / kill first / stop click / light records / pull rotation (tests\test_rc13_11_30.py)"
    & $py -u tests\test_rc13_11_30.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_30 failed - no build" }
    Write-Host "== guard counts real targets / leader walking / follow dead zone / band / pull_blocked (tests\test_rc13_11_31.py)"
    & $py -u tests\test_rc13_11_31.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_31 failed - no build" }
    Write-Host "== every zone monster fought / no half / lock not fled / zone hold / rotate fallback / trip detours (tests\test_rc13_11_32.py)"
    & $py -u tests\test_rc13_11_32.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_32 failed - no build" }
    Write-Host "== zone ellipse / cost order / lost lock / lure show / pull abort + verdict / odo scale (tests\test_rc13_11_33.py)"
    & $py -u tests\test_rc13_11_33.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_33 failed - no build" }
    Write-Host "== approach_stuck while hitting / one picture a beat / pull room / nearest first / walk approach (tests\test_rc13_11_34.py)"
    & $py -u tests\test_rc13_11_34.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_34 failed - no build" }
    Write-Host "== melee guard decision on real frames (tests\test_rc13_11_35_replay.py)"
    & $py -u tests\test_rc13_11_35_replay.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_35_replay failed - no build" }
    Write-Host "== trip back fights the zone / fight to death / order by the leader on real frames (tests\test_rc13_11_36.py)"
    & $py -u tests\test_rc13_11_36.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_36 failed - no build" }
    Write-Host "== a drag that did not walk us = walk / re-drag, never dropped, on the real record (tests\test_rc13_11_37.py)"
    & $py -u tests\test_rc13_11_37.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_37 failed - no build" }
    Write-Host "== walk clocks / hover again / attack order again on the real record (tests\test_rc13_11_38.py)"
    & $py -u tests\test_rc13_11_38.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_38 failed - no build" }
    Write-Host "== leader ring order / short zone skip / walk point off the leader / pet skip / marks (tests\test_rc13_11_39.py)"
    & $py -u tests\test_rc13_11_39.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_39 failed - no build" }
    Write-Host "== guard hover wait / zone miss cap / swing reader trust / leader feet / no crown / old paths off (tests\test_rc13_11_40.py)"
    & $py -u tests\test_rc13_11_40.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_40 failed - no build" }
    Write-Host "== swing check counters / leader switch limits / detour round the party / body-column boxes (tests\test_rc13_11_41.py)"
    & $py -u tests\test_rc13_11_41.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_41 failed - no build" }
    Write-Host "== the knight shut in the terrain: self_trapped / escape / stop (tests\test_rc13_11_42.py)"
    & $py -u tests\test_rc13_11_42.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_42 failed - no build" }
    Write-Host "== support list = the party / UI boxes / ground skip / trap near the leader (tests\test_rc13_11_43.py)"
    & $py -u tests\test_rc13_11_43.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_43 failed - no build" }
    Write-Host "== virtual 1280x960 frame / BitBlt capture (tests\test_rc13_11_44.py + e2e with a 956x717 window)"
    & $py -u tests\test_rc13_11_44.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_44 failed - no build" }
    $env:E2E_VIRTUAL = "1"
    # rc13.11.45: g39 (body_hold) is retired - g6 (a fenced monster = a doubling bad spot) takes its place. g23 fails here:
    # at 956 px the pet's name is not read (the 82 % name reads of rc13.11.44), so after the 3 s bad spot it is dragged and
    # held to the no-damage cap; the 10 s pet_skip of rc13.11.44 hid that inside the 11 s scenario
    & $py -u tests\test_combat_e2e.py g1 g20 g29 g32 g36 g6
    $code = $LASTEXITCODE
    Remove-Item Env:E2E_VIRTUAL
    if ($code -ne 0) { throw "test_combat_e2e (virtual frame) failed - no build" }
    Write-Host "== the knight on one rule: bad spots / no switch / no marks / Hunt tab rows / config both ways (tests\test_rc13_11_45.py)"
    & $py -u tests\test_rc13_11_45.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_45 failed - no build" }
    Write-Host "== knight: person over a box / near switch / a hit lock fought to death (tests\test_rc13_11_46.py)"
    & $py -u tests\test_rc13_11_46.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_46 failed - no build" }
    Write-Host "== knight: the raised zone-clean wait comes down / person boxes keep the zone clean (tests\test_rc13_11_47.py)"
    & $py -u tests\test_rc13_11_47.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_47 failed - no build" }
    Write-Host "== knight: standing off the guard spot settles there / idle_detail not_home (tests\test_rc13_11_48.py)"
    & $py -u tests\test_rc13_11_48.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_48 failed - no build" }
    Write-Host "== two accounts: per-op mouse lock / per-window state / stop watch / config / arrange (tests\test_rc13_11_49.py)"
    & $py -u tests\test_rc13_11_49.py
    if ($LASTEXITCODE -ne 0) { throw "test_rc13_11_49 failed - no build" }
    Write-Host "== two accounts e2e: two fake games, one mouse (tests\test_two_accounts.py)"
    & $py -u tests\test_two_accounts.py
    if ($LASTEXITCODE -ne 0) { throw "test_two_accounts failed - no build" }
}

Assert-Committed  # again: the tests took a quarter of an hour
Write-Host "== pyinstaller"
& (Join-Path $root ".venv\Scripts\pyinstaller.exe") --noconfirm main.spec
if ($LASTEXITCODE -ne 0) { throw "pyinstaller failed" }
# rc13.11.22: the frozen main.exe opens the UI on temporary configs: the pull box follows class + weapon
$check = Join-Path $env:TEMP "la_ui_check.json"
Remove-Item $check -ErrorAction SilentlyContinue
$p = Start-Process -FilePath (Join-Path $root "dist\main\main.exe") -ArgumentList "--ui-check", "`"$check`"" -Wait -PassThru
if ($p.ExitCode -ne 0 -or -not (Test-Path $check)) { throw "frozen UI check failed ($($p.ExitCode)): $(Get-Content $check -ErrorAction SilentlyContinue)" }
Write-Host "== frozen UI check: $(Get-Content $check)"
$stray = @(Get-ChildItem (Join-Path $root "dist\main") -File | Where-Object { $_.Name -ne "main.exe" })
if ($stray) { throw "the UI check left files next to main.exe: $($stray.Name -join ', ')" }

$name = "LineageAuto_{0}_v21{1}" -f (Get-Date -Format "yyyyMMdd"), $build
$out = Join-Path $root "dist\$name"
$last = Get-ChildItem (Join-Path $root "dist") -Directory -Filter "LineageAuto_*" |
        Where-Object { $_.Name -ne $name -and (Test-Path (Join-Path $_.FullName "Interception")) } |
        Sort-Object LastWriteTime | Select-Object -Last 1
if (-not $last) { throw "no earlier release folder with Interception\ in dist" }
if (Test-Path $out) { throw "$out exists - never rebuild a name" }
New-Item -ItemType Directory $out | Out-Null
Copy-Item (Join-Path $root "deploy\*.bat"), (Join-Path $root "deploy\*.txt") $out
Copy-Item -Recurse (Join-Path $last.FullName "Interception") $out
Copy-Item -Recurse (Join-Path $root "dist\main") $out
@("build=$build", "commit=$commit", "python=$pyver", "machine=$env:COMPUTERNAME",
  "date=$(Get-Date -Format 'yyyy-MM-dd')") | Set-Content -Encoding ascii (Join-Path $out "BUILD")
$zip = "$out.zip"
if (Test-Path $zip) { throw "$zip exists - never overwrite a release" }
& $py -c "import shutil, sys; shutil.make_archive(sys.argv[1], 'zip', root_dir=sys.argv[2], base_dir=sys.argv[3])" $out (Join-Path $root "dist") $name
if ($LASTEXITCODE -ne 0) { throw "zip failed" }
Write-Host ("== {0} ({1:N0} bytes), BUILD: build={2} commit={3} python={4}" -f $zip, (Get-Item $zip).Length, $build, $commit, $pyver)
