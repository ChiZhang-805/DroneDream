# Security policy

Release signatures follow the repository's
[Code signing policy](#code-signing-policy). Local data, optional network
connections, third-party providers, and deletion behavior are documented in
the [Privacy policy](#dronedream-privacy-policy).

## Supported releases

DroneDream is currently a development preview. Security fixes are applied to
the newest source revision and the newest published desktop installer only.
Older preview installers and Runtime images should be upgraded rather than
kept in service.

## Reporting a vulnerability

Please do not open a public issue for an unpatched vulnerability, exposed
credential, unsafe archive, path traversal, authentication bypass, or command
execution problem. Email **cz005623@gmail.com** with:

- the affected version or commit;
- the operating system and deployment mode;
- concise reproduction steps;
- the expected and observed result; and
- any logs or proof of concept with secrets removed.

You should receive an acknowledgement within seven days. Please allow a
reasonable remediation and release window before public disclosure.

## Safety boundary

DroneDream automates simulation and optimization around PX4 and Gazebo. Its
outputs are research artifacts, not flight certification. A parameter set that
passes SITL can still be unsafe on real hardware because of unmodelled
dynamics, sensor faults, actuator limits, environmental effects, or integration
differences. Validate recommendations in progressively more realistic,
controlled environments and follow the vehicle, airspace, and operator safety
requirements that apply to you.

The product treats advanced environment effects as present only when the
launcher returns verifiable evidence that they were physically injected. A UI
selection or configuration value alone is not proof of a simulated effect.

## Credential handling

- Never commit API keys, signing certificates, SSH keys, access tokens, or
  production `.env` files.
- Use the encrypted job-secret path for model-provider credentials.
- Keep authentication enabled on every network-accessible deployment.
- Verify installer and Runtime SHA-256 values; use signed release manifests
  when publishing Runtime images. Runtime Ed25519 signatures do not sign the
  Windows executable. The `1.0.0` release candidate must not be presented as a
  trusted-publisher release until the exact NSIS bytes pass Authenticode
  verification.

## Audited dependency exception

The frontend is a browser-only Vite single-page application built with
`createBrowserRouter`. It does not install or enable React Router's RSC or
server-runtime packages. The dependency gate therefore records
`GHSA-qwww-vcr4-c8h2` as non-applicable while this architecture remains true:
that advisory concerns React Server Components action handling. The audit
script pins the reviewed React Router version, refuses the exception if an RSC
package is added, and continues to fail on every other high or critical npm
advisory.

# Code signing policy

**Check the exact build you downloaded.** The
[release notes](https://github.com/ChiZhang-805/DroneDream/releases)
identify the files for each build. A Tauri signature authenticates the update
to DroneDream. A SHA-256 checksum lets you compare the file with the published
digest. Neither establishes the publisher in Windows.

The five Windows installers in [build 2457](https://github.com/ChiZhang-805/DroneDream/releases/tag/five-edition-v1.0.0-build-2457)
ship with Tauri update signatures and SHA-256 checksums. They have no Windows
publisher signature. Windows may show **Unknown publisher**. A completed test
signing does not authorize production signing.

For Windows releases signed through the SignPath Foundation program, the
following acknowledgment applies:

“Free code signing provided by [SignPath.io](https://signpath.io/), certificate by [SignPath Foundation](https://signpath.org/).”

## How to check a download

1. Match the edition, build and installer filename to its GitHub release.
2. Run `Get-FileHash -Algorithm SHA256 -LiteralPath '.\installer.exe'` in
   PowerShell with your actual file path. Compare the result with the
   checksum for that exact installer.
3. For a release advertised as signed by SignPath Foundation, open
   **Properties → Digital Signatures → Details** on the installer. Verify
   that Windows reports a valid signature from **SignPath Foundation**.
   Check the installed application the same way.

If a checksum differs or an advertised signature is missing, invalid or from
an unexpected publisher, stop and [report the issue](#reporting-a-vulnerability).

## Scope

This policy covers the DroneDream Windows desktop application and its NSIS
installer. Only binaries produced from the public
[ChiZhang-805/DroneDream](https://github.com/ChiZhang-805/DroneDream)
repository by the repository's GitHub Actions release workflow are eligible
for a DroneDream release signature.

The separately downloaded DroneDreamRuntime image is not an Authenticode
binary. It is governed by its own signed release manifest, checksums, pinned
source revisions, and third-party notices. A Runtime manifest signature must
never be described as a Windows publisher signature.

## Team roles

- **Authors and committers:** [Chi Zhang (@ChiZhang-805)](https://github.com/ChiZhang-805).
- **Reviewers:** Chi Zhang reviews contributions from people without direct
  commit access and reviews security-sensitive changes to the build,
  installer, updater and signing configuration before release.
- **Approver:** Chi Zhang must manually approve every production signing
  request in SignPath. A tag or successful build alone cannot authorize signing.

Team members must use multi-factor authentication on GitHub and SignPath.
The project is currently maintained by one person. If another person receives
write or signing authority, this section and the repository CODEOWNERS file
must be updated before that authority is used.

## Production signing process

1. The release version is explicitly approved by the project owner and is
   synchronized across the Tauri, Cargo, npm, UI, updater, and website
   metadata. Ordinary changes do not silently increment the version.
2. GitHub Actions builds all five editions from the same public source commit.
   JavaScript and Rust dependencies are installed from committed lockfiles.
3. Tests, linting, type checking, Rust formatting and Clippy, installer
   localization checks, Runtime planner checks, and the release-source policy
   audit must pass before signing.
4. For each edition, the unpacked DroneDream executable is uploaded as a GitHub
   Actions artifact and submitted to SignPath with verified GitHub origin
   metadata. After manual approval, the signed executable is used to create
   the NSIS installer.
5. The NSIS installer is uploaded as a second GitHub Actions artifact and
   submitted to SignPath. After manual approval, both the installed
   application executable and installer must pass Windows Authenticode
   verification with status `Valid`.
6. The exact Authenticode-signed installer is then signed with the independent
   Tauri updater key. SHA-256 and updater metadata are generated only after
   the final installer bytes exist.
7. GitHub publishes an immutable versioned release. The public website may be
   updated only with the identical installer bytes, checksum, and version.

Test-signed artifacts are for integration checks only. They must never be
distributed as production releases. A failed production verification blocks
publication and keeps the existing update channels in place.

## Signing-key protection

For Foundation signing, SignPath manages the Authenticode private key in
hardware security infrastructure. It is not exported to this repository or to
GitHub Actions. The separate Tauri updater private key is stored only as an
encrypted GitHub Actions secret and in an access-controlled maintainer backup;
it is never committed, logged, uploaded as a build artifact, or included in an
installer.

## Artifact restrictions

Each application and installer must match the expected DroneDream edition,
filename and product metadata in the [edition configurations](https://github.com/ChiZhang-805/DroneDream/blob/main/release/desktop/config/updates/families.json).
Product and file versions must match the approved release version across
all five editions. The signing configuration must reject unexpected metadata.
Third-party binaries must not be re-signed as DroneDream binaries.

The release workflow and all scripts that determine signed contents are owned
by `@ChiZhang-805` through `.github/CODEOWNERS`. Changes to this policy, the
privacy policy, the release workflow, signing configuration, installer, or
release scripts require code-owner review.

## Privacy and security

DroneDream's data handling and network behavior are documented in the
[Privacy policy](#dronedream-privacy-policy). Vulnerability reporting and the simulation-safety
boundary are documented in the [Security policy](#security-policy).

Questions about this policy may be sent to **cz005623@gmail.com**.

# DroneDream Privacy Policy

Effective date: October 20, 2026

This Privacy Policy explains how DroneDream handles information when you use
the DroneDream website, account services, community features, cloud features,
or official desktop applications. Questions and deletion requests may be sent
to **cz005623@gmail.com**.

## Information we collect

### Account and sign-in information

When you create or use a DroneDream account, we may process your email address,
account identifier, display name, profile image, authentication provider, and
sign-in timestamps. If you use Google, GitHub, or Slack to sign in, DroneDream
requests only the basic identity information needed to authenticate you: your
provider account identifier, email address, name, and profile image when the
provider makes them available.

DroneDream does not request access to Google Drive, Gmail, Google Calendar,
GitHub repositories, Slack messages, contacts, or files through these sign-in
flows.

### Content and cloud-service information

Depending on the features you choose, we may process:

- community topics, comments, reactions, uploaded images, and the public name
  or profile image shown with that content;
- organization membership, software entitlements, plan and allowance status,
  and payment-order status;
- cloud-hosted assistant conversations, uploaded files, generated artifacts,
  workspace preferences, and model-usage records; and
- support messages and other information you deliberately send to us.

Payment providers process payment credentials under their own privacy policies.
DroneDream records the information needed to confirm an order and activate the
corresponding plan, but does not store full payment-card details.

### Technical information

Our hosting, authentication, storage, and security providers may process IP
addresses, browser or device information, request timestamps, security events,
and service logs needed to deliver and protect the service. DroneDream does not include first-party advertising,
use behavioral advertising, or sell personal information.

## How we use information

We use information to:

- create and secure accounts, complete sign-in, and keep sessions active;
- show your chosen name and profile image across DroneDream products;
- provide community, organization, subscription, assistant, and storage
  features you request;
- operate, troubleshoot, secure, and improve the service; and
- comply with applicable law and enforce the Terms of Service.

## Google user data

When you choose **Continue with Google**, Google sends DroneDream the basic
identity fields authorized on the consent screen. We use those fields only to
create or match your DroneDream account, authenticate your session, and display
your account name or image.

The account identifier and available profile fields may be stored with your
DroneDream account by our authentication and database provider. We do not use
Google user data for advertising, sell it, or disclose it to unrelated third
parties. It is shared only with service providers acting on our behalf, when
you direct us to share it, or when disclosure is legally required.

You can disconnect DroneDream from your Google Account and can request deletion
of the corresponding DroneDream account data. Revoking Google access stops new
Google sign-ins but does not by itself delete information already stored in
your DroneDream account.

## Local desktop data

DroneDream is designed to keep flight and engineering work local when local
features are used. The desktop applications may store settings, session drafts,
jobs, parameters, tracks, scenarios, metrics, run history, logs, simulation
telemetry, reports, Runtime installation state, and application caches on your
computer.

Each model-provider API key is excluded from persistent preference storage. A key
may be held during the current session and, when a model-guided local job needs
it, an encrypted per-job copy may remain in the local backend database until
that job reaches a terminal state.

Local application traffic normally stays on the loopback interface between the
desktop UI and the local DroneDream backend. Information leaves the computer
only when you use or configure a networked feature, such as account sign-in,
community publishing, cloud storage, software updates, a model provider, or a
remote deployment.

## Cookies and local storage

DroneDream and its authentication provider use browser or application storage
to maintain signed-in sessions, remember interface preferences, and protect
account flows. These items are functional rather than advertising cookies. You
can clear them through your browser or application settings, although doing so
may sign you out.

## Service providers and disclosure

We use service providers for authentication, database hosting, file storage,
website hosting, email delivery, security, payment processing, and optional
model access. These providers process information under their own terms and our
configuration of their services. Google, GitHub, and Slack also process the
information involved when you choose their sign-in option.

We may disclose information when reasonably necessary to comply with law,
protect users and the service, investigate abuse, or complete a business
transfer. We do not sell personal information.

Official desktop applications may check GitHub Releases for signed software and
Runtime updates. That request may disclose ordinary network metadata to GitHub.

## User control and deletion

We keep account and cloud information for as long as needed to provide the
service, meet legal obligations, resolve disputes, and protect the service.
Public community content may remain visible until it is deleted or moderated.
Security and transaction records may be retained for a limited period after an
account is closed where required for fraud prevention, accounting, or law.

You may update available profile information in DroneDream. To request access,
correction, export, or deletion, email **cz005623@gmail.com** from the address
associated with your account. We may need to verify the request before acting.

Uninstalling a desktop application removes the installed program but may
preserve local diagnostics, experiment data, and the independently installed
DroneDreamRuntime to avoid destroying user work. Complete local removal also
requires deleting DroneDream application data and explicitly removing the
dedicated `DroneDreamRuntime` WSL distribution.

## Security

We use access controls, encrypted network connections, scoped credentials, and
other safeguards appropriate to the service. No method of transmission or
storage is completely secure. Security issues should be reported according to
the [Security Policy](#security-policy).

## Children's privacy

DroneDream is not directed to children under 13, and we do not knowingly create
accounts for children under 13 without any consent required by applicable law.

## International processing

Service providers may process information in countries other than the one in
which you live. Where required, we use available contractual and technical
measures intended to protect that information.

## Changes to this policy

We may update this policy as DroneDream changes. The effective date at the top
identifies the latest published version. Material changes will be presented
through the website, application, or another appropriate notice.

# DroneDream Terms of Service

Effective date: October 20, 2026

These Terms of Service govern your use of the DroneDream website, account
services, community features, cloud features, and official desktop
applications. By creating an account or using these services, you agree to
these terms. Questions may be sent to **cz005623@gmail.com**.

## 1. The service

DroneDream provides tools for planning, simulating, configuring, monitoring,
and documenting unmanned-aircraft work. Features may include local software,
cloud accounts, community publishing, organization workspaces, model-assisted
workflows, downloads, and paid plans.

Some source code and third-party components are offered under separate
open-source licenses. Those licenses govern the corresponding code and do not
replace these terms for hosted services, accounts, or DroneDream branding.

## 2. Accounts and sign-in

You must provide accurate account information and keep access to your account
secure. You are responsible for activity performed through your account unless
you promptly report unauthorized access.

Google, GitHub, and Slack sign-in are optional authentication methods. Your use
of each provider is also governed by that provider's terms. Disconnecting a
provider may prevent that sign-in method from working until another method is
configured.

## 3. Responsible use

You may not use DroneDream to violate law, infringe another person's rights,
interfere with the service, bypass access controls, distribute malware, obtain
unauthorized access, or facilitate unsafe operation.

You remain responsible for aircraft registration, operator qualifications,
airspace permission, mission approval, site safety, weather assessment,
hardware condition, radio links, emergency procedures, and compliance with all
applicable aviation rules.

## 4. Flight and model-assisted outputs

Simulation, generated routes, parameter suggestions, natural-language plans,
and model-assisted responses may be incomplete or incorrect. They are aids for
qualified human review and do not constitute flight authorization, regulatory
approval, or a guarantee of safe operation.

Before any real flight, independently review the mission, verify the aircraft
and payload, validate relevant settings, establish safe operating limits, and
follow the procedures required for the location and operation.

## 5. Your content

You retain ownership of content you submit. You grant DroneDream a limited,
non-exclusive license to host, process, reproduce, and display that content only
as needed to provide, secure, and improve the features you choose.

Community content is public. Do not publish secrets, credentials, personal data
you lack authority to share, or material that violates another person's rights.
We may remove content that violates these terms or creates a material risk to
users or the service.

## 6. Third-party services

DroneDream may connect to identity providers, model providers, payment
processors, software repositories, mapping systems, simulators, or services
configured by you. Third-party services operate under their own terms and
privacy policies. DroneDream is not responsible for their independent acts,
availability, or content.

## 7. Paid features

If you purchase a paid plan, the price, billing period, included allowance, and
available payment methods shown at checkout apply to that purchase. Taxes and
refund rights are handled as required by applicable law and the checkout terms
presented for the transaction.

We do not activate a paid plan until the payment provider's result has been
verified. You must not manipulate payment callbacks, allowance records, or
software entitlements.

## 8. Availability and changes

We may maintain, modify, suspend, or discontinue features as the product
develops. We aim to preserve user work and provide reasonable notice for
material hosted-service changes when practical, but we do not guarantee that
every feature will always be available or error-free.

## 9. Suspension and termination

You may stop using DroneDream at any time and may request account deletion as
described in the Privacy Policy. We may restrict or suspend access when
reasonably necessary to address a terms violation, security threat, legal
requirement, non-payment, or material risk to users or the service.

## 10. Disclaimers and liability

To the extent permitted by law, DroneDream is provided "as is" and "as
available," without implied warranties of merchantability, fitness for a
particular purpose, or non-infringement. Rights that cannot lawfully be waived
remain unaffected.

To the extent permitted by law, DroneDream's maintainers and service operators
are not liable for indirect, incidental, special, consequential, or punitive
damages, or for losses caused by unsafe aircraft operation, third-party
services, unauthorized account access, or decisions made without appropriate
human review.

## 11. Changes to these terms

We may update these terms as DroneDream changes. The effective date at the top
identifies the latest published version. If a material change requires notice
or consent under applicable law, we will provide it through the website,
application, email, or another appropriate channel.

## 12. Contact

Questions about these terms may be sent to **cz005623@gmail.com**. Privacy and
deletion requests are handled under the [Privacy Policy](#dronedream-privacy-policy).
