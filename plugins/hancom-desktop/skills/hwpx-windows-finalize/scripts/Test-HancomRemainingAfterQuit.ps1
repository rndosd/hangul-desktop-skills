# Run directly in PowerShell. No Hancom process, COM, files or real PIDs are used.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Hancom.OwnedExit.ps1')
$owner=@{pid=2172;startTicks=639000000000000000;path='C:\Fixture\Hwp.exe'}
$ended=@{handleAcquired=$true;exited=$true;identityMatched=$null;identityError=$null}
function New-Probe([int]$Id,[long]$Ticks) {
    $p=[pscustomobject]@{Id=$Id;StartTime=[datetime]::new($Ticks,[DateTimeKind]::Utc);Path=$owner.path;ProcessName='Hwp'}
    $p | Add-Member ScriptMethod Dispose {}
    $p
}
function Test-Snapshot($Case,$Sequence,$FinalLookup,$WaitState,$ExpectedRemaining,$ExpectedRechecks,$ExpectedError,$Confirmed) {
    $script:snapshots=[Collections.Generic.Queue[string]]::new()
    foreach($s in $Sequence){$script:snapshots.Enqueue($s)}
    $script:lookups=0
    $info=Get-HancomRemainingAfterQuit $owner $WaitState {
        switch($script:snapshots.Dequeue()){
            'own' {New-Probe $owner.pid $owner.startTicks}
            'new' {New-Probe $owner.pid ($owner.startTicks+1)}
            'other' {New-Probe 88 $owner.startTicks}
            'both' {New-Probe $owner.pid $owner.startTicks;New-Probe 88 $owner.startTicks}
            'error' {throw 'snapshot-read-error'}
            'empty' {}
        }
    } {
        param($ProcessId)
        $script:lookups++
        if($ProcessId -ne $owner.pid){throw 'unexpected PID'}
        if($FinalLookup -eq 'present'){New-Probe $owner.pid ($owner.startTicks+1)}
        if($FinalLookup -eq 'error'){throw 'lookup-read-error'}
    }
    if(($info.remaining -join ',') -ne ($ExpectedRemaining -join ',') -or $info.rechecks -ne $ExpectedRechecks -or
       [string]$info.error -ne [string]$ExpectedError -or $info.pidAbsenceConfirmed -ne $Confirmed -or
       $script:snapshots.Count -ne 0 -or $script:lookups -ne [int]($null -ne $FinalLookup)){
        throw "$Case failed: $($info|ConvertTo-Json -Compress)"
    }
}
Test-Snapshot 'ordinary absence' @('empty') $null $ended @() 0 '' $false
Test-Snapshot 'NE stale list then fresh absence' @('own','own','empty') 'absent' $ended @() 2 '' $true
Test-Snapshot 'same PID persists' @('own','own','own','own') $null $ended @(2172) 3 '' $false
Test-Snapshot 'another instance on first list' @('both') $null $ended @(2172,88) 0 '' $false
Test-Snapshot 'another instance on recheck' @('own','other') $null $ended @(88) 1 '' $false
Test-Snapshot 'reused PID in Hwp list' @('own','new') $null $ended @(2172) 1 'OWNERSHIP_MISMATCH_IN_REMAINING_LIST' $false
Test-Snapshot 'same PID outside Hwp list' @('own','empty') 'present' $ended @() 1 'PID_STILL_PRESENT_AFTER_HWP_LIST_CLEARED' $false
Test-Snapshot 'Hwp list error' @('own','error') $null $ended @(2172) 1 'snapshot-read-error' $false
Test-Snapshot 'PID probe error' @('own','empty') 'error' $ended @() 1 'lookup-read-error' $false
Test-Snapshot 'no handle' @('own') $null @{exited=$true} @(2172) 0 '' $false
Test-Snapshot 'identity conflict' @('own') $null @{handleAcquired=$true;exited=$true;identityMatched=$false} @(2172) 0 '' $false
Write-Output 'PASS 11 post-Quit process-list fixtures'
