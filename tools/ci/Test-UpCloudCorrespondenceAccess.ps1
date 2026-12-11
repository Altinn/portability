# Run locally from a tester workstation. No tokens or business mutations.
# Requires PowerShell 7 and curl.exe on Windows, or curl on other platforms.
param(
    [Parameter(Mandatory)][string]$BaseUrl,
    [Parameter(Mandatory)][ValidateSet('Approved','Unapproved')][string]$Source,
    [switch]$RestrictedHealth
)
$ErrorActionPreference = 'Stop'
if ($BaseUrl -cnotmatch '^https://lb-[a-z0-9-]+\.upcloudlb\.com$') { throw 'Use the verified UpCloud HTTPS hostname, without trailing slash.' }
$curl = if ($IsWindows) { 'curl.exe' } else { 'curl' }
function Test-Http([string]$Path, [string]$Method, [int[]]$Expected, [bool]$ExpectMarker) {
    $tmp = New-TemporaryFile
    try {
        $status = & $curl -4 --noproxy '*' --silent --show-error --max-time 20 --max-filesize 65536 --request $Method --output $tmp.FullName --write-out '%{http_code}' "$BaseUrl$Path"
        if ($LASTEXITCODE -ne 0) { throw 'HTTPS request failed.' }
        $isMarker = ([string](Get-Content -LiteralPath $tmp.FullName -Raw)).Trim() -ceq 'CORRESPONDENCE_POC_ACCESS_DENIED'
        if ([int]$status -notin $Expected -or $isMarker -ne $ExpectMarker) { throw "Unexpected status/policy for $Method $Path : $status. Stop and review." }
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
if ($Source -eq 'Approved') { Test-Http $probe 'GET' @(401,403) $false } else { Test-Http $probe 'GET' @(403) $true }
Write-Host 'CLIENT_ACCESS_CHECK_OK (not authenticated business testing)'
