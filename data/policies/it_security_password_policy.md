# Deskline IT Security & Password Policy

**Document ID:** IT-POL-001  
**Effective Date:** January 1, 2026  
**Owner:** Information Security & IT (`it`)  
**Applies To:** All employees, contractors, interns, and temporary staff with Deskline system access

## Multi-Factor Authentication (MFA)

**Multi-Factor Authentication (MFA)** is mandatory for all Deskline accounts and systems without exception:

- Single Sign-On (Okta), corporate email (Google Workspace), source control (GitHub), cloud consoles (AWS/GCP), VPN, and HR/Payroll portals must enforce MFA.
- **Hardware security keys (FIDO2/WebAuthn)** or **app-based TOTP/passkeys** (1Password, Okta Verify) are the approved MFA methods.
- **SMS OTP** is **not permitted** for engineering, finance, HR, or admin accounts due to SIM-swap risks.
- Employees must enroll at least **two** MFA factors (primary + backup) during onboarding. Lost MFA devices must be reported to IT Support immediately to trigger a verified reset.

## Password Standards and Rotation

Deskline follows modern NIST-aligned authentication hygiene:

- All corporate passwords must be at least **14 characters** long and unique to Deskline (never reused from personal accounts).
- Store all work credentials exclusively in the company-issued **1Password Business** vault; saving passwords in plain-text files, spreadsheets, Slack messages, or browser autofill is prohibited.
- **Scheduled Password Rotation:** Standard user SSO passwords rotate every **180 days** unless backed by phishing-resistant passkeys/FIDO2 keys. Privileged/admin credentials and service-account secrets rotate every **90 days**.
- Immediate mandatory password reset is required whenever a credential is suspected of compromise, shared accidentally, or flagged by breach monitoring.
- Accounts lock automatically for **15 minutes** after **5 consecutive failed login attempts**.

## Corporate VPN Usage

The Deskline corporate VPN (**Tailscale / WireGuard enterprise gateway**) protects internal traffic:

- VPN must be **enabled at all times** when accessing internal staging/production systems, Postgres databases, admin dashboards, or employee HR portals from outside the office.
- VPN is **mandatory** whenever connected to public Wi-Fi (airports, cafes, hotels, coworking spaces).
- Split-tunneling is restricted to pre-approved SaaS traffic; disabling the VPN client to bypass firewall rules or geo-controls is a policy violation.
- VPN sessions expire automatically after **12 hours** and require fresh SSO + MFA re-authentication.

## Phishing and Incident Reporting

Suspicious emails, fake login prompts, unexpected MFA push notifications ("MFA fatigue"), or SMS smishing attempts must be reported immediately:

- Click the **"Report Phish"** button in Gmail or forward the suspicious message as an attachment to `security@deskline.io`.
- Do **not** click links, scan unknown QR codes, open unexpected attachments, or reply to suspected phishing senders.
- If you accidentally clicked a link or entered credentials, **disconnect from Wi-Fi/VPN immediately**, change your SSO password from a trusted device, and file a **High-priority IT Security ticket** within **15 minutes**.
- Employees who report real phishing attempts or suspected incidents in good faith are never penalized.

## USB and Removable Media Restrictions

To prevent malware introduction and unauthorized data exfiltration:

- Personal or unapproved **USB flash drives, external hard drives, and SD cards** are blocked by endpoint policy on all Deskline laptops.
- Temporary read-only or encrypted USB exemptions (e.g., for conference presentations or hardware diagnostics) require a formal IT ticket approved by the employee's manager and IT Security, valid for up to **7 days**.
- All approved file transfers must use corporate **Google Drive** or encrypted internal object storage rather than removable media.

## Screen Lock and Endpoint Protection

Company laptops must run full-disk encryption (FileVault on macOS, BitLocker on Windows) and endpoint detection software (CrowdStrike Falcon). Devices must auto-lock after **5 minutes** of inactivity. Employees may never disable OS firewalls, antivirus agents, or MDM management profiles.
