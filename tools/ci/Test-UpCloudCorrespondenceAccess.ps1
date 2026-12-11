# Run locally from a tester workstation. No tokens or business mutations.
# Supports Windows PowerShell 5.1 and PowerShell 7. Requires native curl.
param(
    [Parameter(Mandatory)][string]$BaseUrl,
    [Parameter(Mandatory)][ValidateSet('Approved','Unapproved','Public')][string]$Source,
    [switch]$RestrictedHealth
)
$ErrorActionPreference = 'Stop'
if ($Source -eq 'Public' -and $RestrictedHealth) { throw 'Public API mode requires public health endpoints.' }
if ($BaseUrl -cnotmatch '^https://lb-[a-z0-9-]+\.upcloudlb\.com$') { throw 'Use the verified UpCloud HTTPS hostname, without trailing slash.' }
# Resolve a native executable, never the Windows PowerShell curl alias.
$curlCommand = Get-Command -Name curl.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
if (-not $curlCommand) {
    $curlCommand = Get-Command -Name curl -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
}
if (-not $curlCommand) { throw 'Native curl executable not found. Install curl and ensure it is on PATH.' }
$curl = $curlCommand.Path
function Test-Http([string]$Path, [string]$Method, [int[]]$Expected, [bool]$ExpectMarker) {
    $tmp = New-TemporaryFile
    try {
        $status = & $curl -4 --noproxy '*' --silent --show-error --max-time 20 --max-filesize 65536 --request $Method --output $tmp.FullName --write-out '%{http_code}' "$BaseUrl$Path"
        if ($LASTEXITCODE -ne 0) { throw 'HTTPS request failed.' }
        # An authentication challenge (HTTP 401) may have an empty response body.
        # ReadAllText returns an empty string for an empty file, not $null.
        $body = [System.IO.File]::ReadAllText($tmp.FullName)
        $isMarker = $false
        if (-not [string]::IsNullOrEmpty($body)) {
            $isMarker = $body.Trim() -ceq 'CORRESPONDENCE_POC_ACCESS_DENIED'
        }
        if ([int]$status -notin $Expected -or $isMarker -ne $ExpectMarker) { throw "Unexpected status/policy for $Method $Path : $status (LB deny marker: $isMarker; expected: $ExpectMarker). Stop and review." }
        Write-Host "$Method $Path : $status (policy as expected)"
    } finally { Remove-Item -LiteralPath $tmp.FullName -Force }
}
if ($RestrictedHealth -and $Source -eq 'Unapproved') {
    Test-Http '/healthz' 'GET' @(403) $true
    Test-Http '/health' 'GET' @(403) $true
} else {
    Test-Http '/healthz' 'GET' @(200) $false
    Test-Http '/health' 'GET' @(200) $false
}
foreach ($path in @('/','/hangfire','/correspondence/api/v1/swagger/index.html','/correspondence/api/v1/statistics','/correspondence/api/v1/correspondence/admin')) { Test-Http $path 'GET' @(403) $true }
Test-Http '/healthz' 'POST' @(403) $true
$probe = '/correspondence/api/v1/correspondence/00000000-0000-0000-0000-000000000001/details'
if ($Source -in @('Approved','Public')) { Test-Http $probe 'GET' @(401,403) $false } else { Test-Http $probe 'GET' @(403) $true }
Write-Host 'CLIENT_ACCESS_CHECK_OK (not authenticated business testing)'
