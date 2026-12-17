$ErrorActionPreference = "Stop"
$PSNativeCommandUseErrorActionPreference = $true

$repositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..\..\..")).Path
$frontendRoot = Join-Path $repositoryRoot "apps\web"
$releaseConfigPath = Join-Path $frontendRoot "downloads.json"
$tauriConfigPath = Join-Path $repositoryRoot "apps\desktop\src\tauri.conf.json"
$policyPath = Join-Path $repositoryRoot "SECURITY.md"
$release = $null
$releaseEditionsOverride = $null
$repository = if ($env:GITHUB_REPOSITORY) { [string]$env:GITHUB_REPOSITORY } else { "ChiZhang-805/DroneDream" }
$releaseTagOverride = ([string]$env:DRONEDREAM_RELEASE_TAG).Trim()
if (-not $releaseTagOverride -and $env:GITHUB_ACTIONS -ceq "true") {
    $releaseListJson = & gh release list --repo $repository --limit 100 --json tagName,isDraft
    if ($LASTEXITCODE -ne 0) { throw "Unable to list published synchronized releases." }
    $releaseCandidates = @(
        $releaseListJson | ConvertFrom-Json |
            Where-Object { -not $_.isDraft } |
            ForEach-Object {
                $match = [regex]::Match(
                    [string]$_.tagName,
                    '^five-edition-v\d+\.\d+\.\d+-build-(?<build>[1-9][0-9]*)$'
                )
                if ($match.Success) {
                    [pscustomobject]@{
                        tagName = [string]$_.tagName
                        buildNumber = [long]$match.Groups['build'].Value
                    }
                }
            }
    )
    $latestRelease = $releaseCandidates |
        Sort-Object -Property buildNumber -Descending |
        Select-Object -First 1
    if ($null -eq $latestRelease) { throw "No published synchronized software release was found." }
    $releaseTagOverride = [string]$latestRelease.tagName
}
if ($releaseTagOverride) {
    if ($releaseTagOverride -cnotmatch '^five-edition-v(?<version>\d+\.\d+\.\d+)-build-(?<build>[1-9][0-9]*)$') {
        throw "Invalid synchronized release tag: $releaseTagOverride"
    }
    $releaseVersionOverride = [string]$Matches.version
    $releaseBuildOverride = [long]$Matches.build
    $releaseView = & gh release view $releaseTagOverride --repo $repository --json publishedAt,isDraft,assets
    if ($LASTEXITCODE -ne 0) { throw "Unable to read synchronized release $releaseTagOverride" }
    $publishedRelease = $releaseView | ConvertFrom-Json
    if ($publishedRelease.isDraft) { throw "Synchronized release is still a draft: $releaseTagOverride" }
    $publishedDate = ([DateTimeOffset]::Parse([string]$publishedRelease.publishedAt)).UtcDateTime.ToString('yyyy-MM-dd')
    $assetBaseUrlOverride = "https://github.com/$repository/releases/download/$releaseTagOverride"
    function Read-PublishedAssetText([string]$Uri) {
        $content = (Invoke-WebRequest -Uri $Uri -UseBasicParsing).Content
        if ($content -is [byte[]]) { return [Text.Encoding]::UTF8.GetString($content) }
        return [string]$content
    }
    $assetByName = @{}
    foreach ($asset in $publishedRelease.assets) { $assetByName[[string]$asset.name] = $asset }
    $products = [ordered]@{
        universal = "DroneDream-Universal"
        sim = "DroneDream-Sim"
        lab = "DroneDream-Lab"
        field = "DroneDream-Field"
        autonomy = "DroneDream-Agent"
    }
    $releaseEditionsOverride = [Collections.Generic.List[object]]::new()
    foreach ($entry in $products.GetEnumerator()) {
        $installerName = "$($entry.Value)_${releaseVersionOverride}_x64-setup.exe"
        foreach ($requiredName in @($installerName, "$installerName.sha256", "$installerName.sig", "$installerName.receipt.json")) {
            if (-not $assetByName.ContainsKey($requiredName)) { throw "Synchronized release asset is missing: $requiredName" }
        }
        $checksum = ((Read-PublishedAssetText "$assetBaseUrlOverride/$installerName.sha256").Trim() -split '\s+')[0].ToLowerInvariant()
        $receipt = Read-PublishedAssetText "$assetBaseUrlOverride/$installerName.receipt.json" | ConvertFrom-Json
        if ($checksum -notmatch '^[a-f0-9]{64}$' -or
            [long]$receipt.buildNumber -ne $releaseBuildOverride -or
            [string]$receipt.sourceCommit -notmatch '^[a-f0-9]{40}$') {
            throw "Synchronized release metadata is invalid for $installerName"
        }
        $editionMetadata = [ordered]@{
            id = [string]$entry.Key
            status = "published"
            version = $releaseVersionOverride
            fileName = $installerName
            downloadUrl = "$assetBaseUrlOverride/$installerName"
            checksumUrl = "$assetBaseUrlOverride/$installerName.sha256"
            signatureUrl = "$assetBaseUrlOverride/$installerName.sig"
            receiptUrl = "$assetBaseUrlOverride/$installerName.receipt.json"
            sizeBytes = [long]$assetByName[$installerName].size
            sha256 = $checksum
            sourceCommit = [string]$receipt.sourceCommit
            publishedAt = $publishedDate
        }
        if ($entry.Key -ceq 'universal') {
            $release = [pscustomobject]@{
                edition = "universal"
                buildNumber = $releaseBuildOverride
                version = $releaseVersionOverride
                fileName = $installerName
                releaseTag = $releaseTagOverride
                sha256 = $checksum
                sizeBytes = [long]$assetByName[$installerName].size
                publishedAt = $publishedDate
            }
        } else {
            $releaseEditionsOverride.Add($editionMetadata)
        }
    }
} else {
    $preview = Get-Content -LiteralPath $releaseConfigPath -Raw | ConvertFrom-Json
    $installer = $preview.installers.universal
    $release = [pscustomobject]@{
        edition = "universal"
        buildNumber = $preview.buildNumber
        version = $preview.version
        fileName = $installer.fileName
        releaseTag = "five-edition-v$($preview.version)-build-$($preview.buildNumber)"
        sha256 = $installer.sha256
        sizeBytes = $installer.sizeBytes
        publishedAt = $preview.publishedAt
    }
}
$tauriConfig = Get-Content -LiteralPath $tauriConfigPath -Raw | ConvertFrom-Json
$policies = (Get-Content -LiteralPath $policyPath -Encoding UTF8 -Raw) -split '(?m)^# '
function Get-PolicySection([string]$Title) {
    $matchesFound = @($policies | Where-Object { ($_ -split '\r?\n', 2)[0] -ceq $Title })
    if ($matchesFound.Count -ne 1) { throw "Expected one section in SECURITY.md for $Title" }
    return $matchesFound[0]
}
$codeSigningPolicy = Get-PolicySection "Code signing policy"
$privacyPolicy = Get-PolicySection "DroneDream Privacy Policy"
$termsOfService = Get-PolicySection "DroneDream Terms of Service"

$version = [string]$release.version
$fileName = [string]$release.fileName
$releaseTag = [string]$release.releaseTag
$sha256 = ([string]$release.sha256).ToLowerInvariant()
$sizeBytes = [long]$release.sizeBytes
$publishedAt = [string]$release.publishedAt
$hasEdition = $null -ne $release.PSObject.Properties['edition']
$hasBuildNumber = $null -ne $release.PSObject.Properties['buildNumber']
$edition = if ($hasEdition) { [string]$release.edition } else { "" }
$buildNumber = if ($hasBuildNumber) { [long]$release.buildNumber } else { 0 }
$editionProducts = @{
    universal = "DroneDream-Universal"
    sim = "DroneDream-Sim"
    lab = "DroneDream-Lab"
    field = "DroneDream-Field"
    autonomy = "DroneDream-Agent"
}

if ($hasEdition -xor $hasBuildNumber) {
    throw "Pages edition release metadata must include both edition and buildNumber."
}
if ($hasEdition) {
    if (-not $editionProducts.ContainsKey($edition)) {
        throw "Unsupported Pages release edition: $edition"
    }
    if ($buildNumber -le 0) { throw "Pages release buildNumber must be positive." }
    $expectedFileName = "$($editionProducts[$edition])_${version}_x64-setup.exe"
    $expectedReleaseTag = "five-edition-v$version-build-$buildNumber"
} else {
    $expectedFileName = "DroneDream_${version}_x64-setup.exe"
    $expectedReleaseTag = $null
}

if ($version -notmatch '^\d+\.\d+\.\d+$') { throw "Invalid Pages release version: $version" }
if ($version -ne [string]$tauriConfig.version) { throw "Pages release version must match the desktop version." }
if ($fileName -ne $expectedFileName) { throw "Pages release file name must be $expectedFileName" }
if ($releaseTag -notmatch '^[A-Za-z0-9._-]+$') { throw "Invalid GitHub release tag: $releaseTag" }
if ($hasEdition -and $releaseTag -cne $expectedReleaseTag) {
    throw "Pages release tag must be $expectedReleaseTag"
}
if ($sha256 -notmatch '^[a-f0-9]{64}$') { throw "Invalid SHA-256 in $releaseConfigPath" }
if ($sizeBytes -le 0) { throw "Pages release size must be positive." }
foreach ($attribution in @(
    "SignPath.io",
    "SignPath Foundation"
)) {
    if ($codeSigningPolicy.IndexOf($attribution, [StringComparison]::Ordinal) -lt 0) {
        throw "The code signing policy is missing required attribution: $attribution"
    }
}
$parsedDate = [DateTime]::MinValue
if (-not [DateTime]::TryParseExact(
    $publishedAt,
    'yyyy-MM-dd',
    [Globalization.CultureInfo]::InvariantCulture,
    [Globalization.DateTimeStyles]::None,
    [ref]$parsedDate
)) { throw "Invalid Pages release date: $publishedAt" }

$assetBaseUrl = "https://github.com/ChiZhang-805/DroneDream/releases/download/$releaseTag"
$metadata = [ordered]@{
    version = $version
    fileName = $fileName
    downloadUrl = "$assetBaseUrl/$fileName"
    checksumUrl = "$assetBaseUrl/$fileName.sha256"
    sha256 = $sha256
    sizeBytes = $sizeBytes
    publishedAt = $publishedAt
}
if ($hasEdition) {
    $metadata["edition"] = $edition
    $metadata["buildNumber"] = $buildNumber
}

$npmCommand = if (Get-Command npm.cmd -ErrorAction SilentlyContinue) { "npm.cmd" } else { "npm" }
$previousReleaseJson = $env:DRONEDREAM_RELEASE_JSON
try {
    $env:DRONEDREAM_RELEASE_JSON = $metadata | ConvertTo-Json -Compress
    & $npmCommand --prefix $frontendRoot run site:build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    & $npmCommand --prefix $frontendRoot run console:build
    if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
} finally {
    if ($null -eq $previousReleaseJson) {
        Remove-Item Env:\DRONEDREAM_RELEASE_JSON -ErrorAction SilentlyContinue
    } else {
        $env:DRONEDREAM_RELEASE_JSON = $previousReleaseJson
    }
}

$outputDirectory = Join-Path $frontendRoot "site-dist"
$assetDirectory = Join-Path $outputDirectory "assets"
$siteHtml = Join-Path $outputDirectory "site.html"
if (-not (Test-Path -LiteralPath $siteHtml -PathType Leaf)) {
    throw "The site build completed without producing $siteHtml"
}
$consoleHtml = Join-Path $outputDirectory "console\index.html"
if (-not (Test-Path -LiteralPath $consoleHtml -PathType Leaf)) {
    throw "The console build completed without producing $consoleHtml"
}
$consoleRoutes = @(
    "assistant",
    "dashboard",
    "jobs\new",
    "history",
    "scenarios",
    "autonomy",
    "autonomy\aircraft",
    "autonomy\maps",
    "autonomy\live",
    "autonomy\plugins",
    "autonomy\plugins\harness",
    "admin",
    "compare",
    "desktop\setup",
    "lab",
    "lab\hardware",
    "lab\validation",
    "field",
    "field\device",
    "field\tuning",
    "field\operations",
    "sim"
)
foreach ($route in $consoleRoutes) {
    $routeDirectory = Join-Path (Join-Path $outputDirectory "console") $route
    New-Item -ItemType Directory -Force -Path $routeDirectory | Out-Null
    $routeHtml = Join-Path $routeDirectory "index.html"
    Copy-Item -LiteralPath $consoleHtml -Destination $routeHtml -Force
    if (-not (Test-Path -LiteralPath $routeHtml -PathType Leaf)) {
        throw "The Pages build failed to produce the console route entry: $route"
    }
}
$productHtml = Join-Path $outputDirectory "product\index.html"
if (-not (Test-Path -LiteralPath $productHtml -PathType Leaf)) {
    throw "The site build completed without producing the three-edition product route."
}
$organizationHtml = Join-Path $outputDirectory "organization\index.html"
if (-not (Test-Path -LiteralPath $organizationHtml -PathType Leaf)) {
    throw "The site build completed without producing the organization management route."
}
$editionAvailabilityJson = Join-Path $outputDirectory "downloads\editions.json"
if (-not (Test-Path -LiteralPath $editionAvailabilityJson -PathType Leaf)) {
    throw "The site build completed without producing edition download availability metadata."
}
if ($null -ne $releaseEditionsOverride) {
    $editionCatalog = [ordered]@{
        schemaVersion = 1
        generatedAt = $publishedDate
        editions = @($releaseEditionsOverride)
    }
    [IO.File]::WriteAllText(
        $editionAvailabilityJson,
        ($editionCatalog | ConvertTo-Json -Depth 5) + [Environment]::NewLine,
        [Text.UTF8Encoding]::new($false)
    )
}
$oauthConsentHtml = Join-Path $outputDirectory "oauth\consent\index.html"
if (-not (Test-Path -LiteralPath $oauthConsentHtml -PathType Leaf)) {
    throw "The site build completed without producing the desktop OAuth consent route."
}
foreach ($locale in @("en", "zh-CN")) {
    foreach ($format in @("md", "pdf")) {
        $manual = Join-Path $outputDirectory "docs/downloads/DroneDream-Manual-$locale.$format"
        if (-not (Test-Path -LiteralPath $manual -PathType Leaf) -or (Get-Item -LiteralPath $manual).Length -eq 0) {
            throw "Missing public manual for $locale ($format)"
        }
    }
}
$privacyHtml = Join-Path $outputDirectory "privacy\index.html"
if (-not (Test-Path -LiteralPath $privacyHtml -PathType Leaf)) {
    throw "The site build completed without producing the public privacy route."
}
$termsHtml = Join-Path $outputDirectory "terms\index.html"
if (-not (Test-Path -LiteralPath $termsHtml -PathType Leaf)) {
    throw "The site build completed without producing the public terms route."
}

# Publish parallel entry points for the classic browsing experience. The React
# application reuses the same page components while the /classic prefix keeps
# every navigation action inside the experience selected by the visitor.
foreach ($classicRoute in @("product", "pricing", "manual", "community", "cli")) {
    $sourceRouteHtml = Join-Path $outputDirectory "$classicRoute\index.html"
    if (-not (Test-Path -LiteralPath $sourceRouteHtml -PathType Leaf)) {
        throw "The site build completed without producing the source route: $classicRoute"
    }
    $classicRouteDirectory = Join-Path $outputDirectory "classic\$classicRoute"
    New-Item -ItemType Directory -Force -Path $classicRouteDirectory | Out-Null
    $classicRouteHtml = Join-Path $classicRouteDirectory "index.html"
    Copy-Item -LiteralPath $sourceRouteHtml -Destination $classicRouteHtml -Force
    if (-not (Test-Path -LiteralPath $classicRouteHtml -PathType Leaf)) {
        throw "The Pages build failed to produce the classic route entry: $classicRoute"
    }
}

$builtJavaScript = @(
    Get-ChildItem -LiteralPath $assetDirectory -Filter "*.js" -File |
        ForEach-Object { Get-Content -LiteralPath $_.FullName -Raw }
) -join "`n"
foreach ($marker in @(
    $fileName,
    $sha256,
    $publishedAt,
    "SECURITY.md#code-signing-policy",
    "SECURITY.md#dronedream-privacy-policy",
    "SECURITY.md#dronedream-terms-of-service",
    "Google user data",
    "DroneDream Terms of Service"
)) {
    if ($builtJavaScript.IndexOf([string]$marker, [StringComparison]::Ordinal) -lt 0) {
        throw "The Pages build did not embed required marker: $marker"
    }
}

foreach ($requiredPolicyText in @(
    "Google user data",
    "cz005623@gmail.com"
)) {
    if ($privacyPolicy.IndexOf($requiredPolicyText, [StringComparison]::Ordinal) -lt 0) {
        throw "The privacy policy is missing required disclosure text: $requiredPolicyText"
    }
}
foreach ($requiredTermsText in @(
    "DroneDream Terms of Service",
    "Responsible use"
)) {
    if ($termsOfService.IndexOf($requiredTermsText, [StringComparison]::Ordinal) -lt 0) {
        throw "The terms of service are missing required text: $requiredTermsText"
    }
}

Copy-Item -LiteralPath $siteHtml -Destination (Join-Path $outputDirectory "index.html") -Force
Copy-Item -LiteralPath $siteHtml -Destination (Join-Path $outputDirectory "404.html") -Force
$downloadsDirectory = Join-Path $outputDirectory "downloads"
New-Item -ItemType Directory -Force -Path $downloadsDirectory | Out-Null

$utf8WithoutBom = New-Object System.Text.UTF8Encoding($false)
$metadataJson = $metadata | ConvertTo-Json
[IO.File]::WriteAllText(
    (Join-Path $downloadsDirectory "latest.json"),
    "$metadataJson$([Environment]::NewLine)",
    $utf8WithoutBom
)
$cnamePath = Join-Path $outputDirectory "CNAME"
$customDomain = ([string]$env:DRONEDREAM_CUSTOM_DOMAIN).Trim().TrimEnd(".")
if ([string]::IsNullOrWhiteSpace($customDomain)) {
    Remove-Item -LiteralPath $cnamePath -Force -ErrorAction SilentlyContinue
} else {
    if (
        $customDomain.Length -gt 253 -or
        $customDomain -notmatch '^(?=.{1,253}$)(?:[A-Za-z0-9](?:[A-Za-z0-9-]{0,61}[A-Za-z0-9])?\.)+[A-Za-z]{2,63}$'
    ) {
        throw "DRONEDREAM_CUSTOM_DOMAIN is not a valid DNS hostname."
    }
    [IO.File]::WriteAllText(
        $cnamePath,
        "$customDomain$([Environment]::NewLine)",
        $utf8WithoutBom
    )
}
[IO.File]::WriteAllText((Join-Path $outputDirectory ".nojekyll"), "", $utf8WithoutBom)

Write-Host "GitHub Pages site built at $outputDirectory"
Write-Host "Release asset: $($metadata.downloadUrl)"
Write-Host "SHA-256: $sha256"
if ([string]::IsNullOrWhiteSpace($customDomain)) {
    Write-Host "Custom domain: disabled (GitHub Pages URL remains canonical)"
} else {
    Write-Host "Custom domain: $customDomain"
}
