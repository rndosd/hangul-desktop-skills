# Read-only post-Quit observation. This helper never signals or terminates a process.
function Test-HancomObservedOwnerMismatch($Probe,$Owner) {
    # An unpinned property can veto ownership but cannot confirm it. Read each field independently.
    try {$value=$Probe.StartTime;if($null -ne $value -and $value.ToUniversalTime().Ticks -ne [long]$Owner.startTicks){return $true}}catch{}
    try {$value=$Probe.ProcessName;if(-not [string]::IsNullOrWhiteSpace($value) -and $value -ne 'Hwp'){return $true}}catch{}
    try {$value=$Probe.Path;if(-not [string]::IsNullOrWhiteSpace($value) -and $value -ine [string]$Owner.path){return $true}}catch{}
    return $false
}

function Get-HancomRemainingAfterQuit {
    param($Owner,$WaitInfo,
          [scriptblock]$ListHwp={Get-Process -Name Hwp -ErrorAction Stop},
          [scriptblock]$LookupPid={param([int]$ProcessId) Get-Process -Id $ProcessId -ErrorAction Stop})
    $info=@{initial=$null;remaining=$null;rechecks=0;pidAbsenceConfirmed=$false;error=$null}
    try {
        while($true) {
            $observed=@()
            try {
                try {$observed=@(& $ListHwp)}catch{if($_.FullyQualifiedErrorId -notlike 'NoProcessFoundForGivenName,*'){throw}}
                $info.remaining=@($observed | ForEach-Object {$_.Id})
                if($null -eq $info.initial){$info.initial=$info.remaining}
                if($info.remaining.Count -eq 0){
                    if($info.rechecks -gt 0){
                        $present=$null
                        try {
                            try {$present=& $LookupPid ([int]$Owner.pid)}catch{if($_.FullyQualifiedErrorId -notlike 'NoProcessFoundForGivenId,*'){throw}}
                            if($null -ne $present){throw 'PID_STILL_PRESENT_AFTER_HWP_LIST_CLEARED'}
                            $info.pidAbsenceConfirmed=$true
                        }finally{if($null -ne $present){$present.Dispose()}}
                    }
                    break
                }
                if($info.remaining.Count -ne 1 -or $info.remaining[0] -ne $Owner.pid -or !$WaitInfo.handleAcquired -or
                   $WaitInfo.exited -ne $true -or $WaitInfo.identityError -or $WaitInfo.identityMatched -eq $false){break}
                if(Test-HancomObservedOwnerMismatch $observed[0] $Owner){throw 'OWNERSHIP_MISMATCH_IN_REMAINING_LIST'}
                if($info.rechecks -ge 3){break}
            } finally {foreach($p in $observed){$p.Dispose()}}
            Start-Sleep -Milliseconds 50
            $info.rechecks++
        }
    }catch{$info.error=$_.Exception.Message}
    return $info
}

function Wait-HancomOwnedExit {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory=$true)]$Owner,
        [ValidateRange(0,10000)][int]$LimitMs=10000,
        [scriptblock]$ProcessLookup={param([int]$ProcessId) Get-Process -Id $ProcessId -ErrorAction Stop}
    )
    $info=@{limitMs=$LimitMs;identityMatched=$null;waited=$false;exited=$null;identityError=$null;handleAcquired=$false;exitObservation=$null;identityReadError=$null;absenceChecks=0}
    $active=$null
    try {
        if ([long]$Owner.pid -le 0 -or [long]$Owner.pid -gt [int]::MaxValue -or [long]$Owner.startTicks -le 0 -or [string]::IsNullOrWhiteSpace($Owner.path)) {
            throw 'INVALID_OWNER: positive PID/startTicks and recorded executable path required.'
        }
        try { $active=& $ProcessLookup ([int]$Owner.pid) }
        catch {
            if ($_.FullyQualifiedErrorId -like 'NoProcessFoundForGivenId,*') {$active=$null}
            else {throw}
        }
        if ($null -eq $active) {$info.exited=$true;$info.exitObservation='PID_ABSENT';return $info}
        try {
            # Pin this instance before reading process metadata; PID is not an instance ID.
            $handle=$active.Handle
            if ($null -eq $handle -or $handle -eq [IntPtr]::Zero) {throw 'No process handle available.'}
            $info.handleAcquired=$true
        } catch {
            $info.identityReadError=$_.Exception.Message
            # After Quit, Get-Process may briefly return an instance whose handle is
            # already unavailable. Observe PID absence within the existing budget;
            # never WaitForExit on an unpinned process or call it identity-matched.
            $absenceClock=[Diagnostics.Stopwatch]::StartNew()
            if (Test-HancomObservedOwnerMismatch $active $Owner) {$info.identityMatched=$false;throw 'OWNERSHIP_MISMATCH: no wait or termination performed.'}
            while ($true) {
                $fresh=$null
                try {
                    try {$fresh=& $ProcessLookup ([int]$Owner.pid);$info.absenceChecks++}
                    catch {if ($_.FullyQualifiedErrorId -notlike 'NoProcessFoundForGivenId,*') {throw};$info.absenceChecks++}
                    if ($null -eq $fresh) {$info.exited=$true;$info.exitObservation='PID_ABSENT_BEFORE_HANDLE';return $info}
                    if (Test-HancomObservedOwnerMismatch $fresh $Owner) {$info.identityMatched=$false;throw 'OWNERSHIP_MISMATCH: no wait or termination performed.'}
                } finally {if ($null -ne $fresh -and $fresh -ne $active) {$fresh.Dispose()}}
                $remainingMs=$LimitMs-[int]$absenceClock.ElapsedMilliseconds
                if ($remainingMs -le 0) {throw 'HANDLE_UNAVAILABLE_PID_PRESENT: no wait or termination performed.'}
                Start-Sleep -Milliseconds ([Math]::Min(50,$remainingMs))
            }
        }
        $state=$active.HasExited
        if ($state -isnot [bool]) {throw 'EXIT_STATE_UNAVAILABLE'}
        if ($state) {$info.exited=$true;$info.exitObservation='HANDLE_EXITED_BEFORE_IDENTITY';return $info}
        $knownMismatch=$false;$complete=$false
        try {
            $ticks=$active.StartTime.ToUniversalTime().Ticks
            if ($ticks -ne [long]$Owner.startTicks) {$knownMismatch=$true}
            $name=$active.ProcessName
            if (-not [string]::IsNullOrWhiteSpace($name) -and $name -ne 'Hwp') {$knownMismatch=$true}
            $path=$active.Path
            if (-not [string]::IsNullOrWhiteSpace($path) -and $path -ine [string]$Owner.path) {$knownMismatch=$true}
            $complete=(-not [string]::IsNullOrWhiteSpace($name) -and -not [string]::IsNullOrWhiteSpace($path))
        } catch {$info.identityReadError=$_.Exception.Message}
        if ($knownMismatch) {
            $info.identityMatched=$false
            throw 'OWNERSHIP_MISMATCH: no wait or termination performed.'
        }
        if (-not $complete -or $info.identityReadError) {
            $state=$active.HasExited
            if ($state -isnot [bool]) {throw 'EXIT_STATE_UNAVAILABLE'}
            if ($state) {$info.exited=$true;$info.exitObservation='HANDLE_EXITED_DURING_IDENTITY';return $info}
            throw 'IDENTITY_UNAVAILABLE_PROCESS_LIVE: no wait or termination performed.'
        }
        $info.identityMatched=$true;$info.waited=$true
        try {$info.exited=$active.WaitForExit($LimitMs)}
        catch {
            $info.identityReadError=$_.Exception.Message
            $state=$active.HasExited
            if ($state -isnot [bool] -or -not $state) {throw}
            $info.exited=$true
        }
        if ($info.exited -ne $true) {throw 'OWNED_EXIT_TIMEOUT: no termination performed.'}
        $info.exitObservation='MATCHED_INSTANCE_EXITED'
    } catch {$info.identityError=$_.Exception.Message}
    finally {if ($null -ne $active) {$active.Dispose()}}
    return $info
}
