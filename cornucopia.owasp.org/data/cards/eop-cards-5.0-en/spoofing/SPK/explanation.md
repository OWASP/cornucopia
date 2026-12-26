## Scenario: PeekABoo's smart cameras ship with "admin / admin" and never ask the owner to change it

### Example

PeekABoo sells bargain-bin home security cameras. Every camera leaves the factory with the same admin login, `admin` / `admin`, and the setup app has a very convenient "Skip for now" button on the change-password screen. Nobody ever considers coming back to change the factory settings, just like nobody goes back to the gym in January after their New Year's Eve promise. An attacker scans the internet for cameras with an open login page and tries a short list of well-known factory passwords. By lunchtime, thousands of PeekABoo cameras take orders from a stranger, who quietly recruits them into a botnet. The owners notice nothing, except that their camera is oddly busy and their Wi-Fi feels like it is running through mashed potatoes.

Don't laugh, this really happened with the Mirai botnet in 2016. Mirai had no clever zero-day exploit. It simply tried a short list of about 60 well-known default username and password pairs on devices that had telnet reachable from the internet. That was enough to infect around 600,000 devices, mostly IoT gadgets like cameras and routers, and to use them in massive DDoS attacks, including the October 2016 attack on the DNS provider Dyn that disrupted many popular websites. The only hacking tool needed was a list of passwords that the manufacturers had practically gift-wrapped for the attackers.

Sources: [Understanding the Mirai Botnet, USENIX Security 2017](https://www.usenix.org/conference/usenixsecurity17/technical-sessions/presentation/antonakakis), [Cloudflare: Inside the Mirai IoT Botnet](https://blog.cloudflare.com/inside-mirai-the-infamous-iot-botnet-a-retrospective-analysis/)

## Threat Modeling

### STRIDE

This is primarily **Spoofing**: the attacker logs in as the legitimate administrator by using a publicly known default credential, so the device cannot tell them apart from the real owner. **Elevation of Privilege** follows, because the attacker immediately gets full administrative control. If the compromised devices are used to attack others, as Mirai did, the result is also a **Denial of Service** against third parties.

### What can go wrong?

**Well-known default credentials:** If every device ships with the same default password, then one leaked or guessed credential compromises the entire product line. Attackers keep lists of these defaults and try them automatically. See the [OWASP Internet of Things Project](https://owasp.org/www-project-internet-of-things/), whose IoT Top 10 (2018) lists weak, guessable, or hardcoded passwords as its first item (I1).

**No forced change at first use:** If the owner is allowed to skip changing the password, most people will, and the device stays vulnerable for its entire life.

**Admin interfaces reachable from the internet:** Exposing telnet, SSH, or a web admin panel to the whole internet lets attackers find and try the default login at scale.

### What are we going to do about it?

**Force a credential change at first use:** Do not let the device or its admin interface be used until a unique password has been set. The [OWASP Application Security Verification Standard (ASVS)](https://owasp.org/www-project-application-security-verification-standard/) 5.0 requirement 6.3.2 says default accounts such as `root`, `admin` or `sa` must not be present or must be disabled. The UK NCSC [device security guidance](https://www.ncsc.gov.uk/collection/device-security-guidance/security-principles/support-appropriate-authentication) adds that if a device cannot securely generate unique passwords, the user must be forced to change the password on first use, and remote access must stay blocked until setup is complete.

**Use unique per-device credentials:** If a credential has to be pre-set, generate a random, unique one for every unit (for example, printed on the device label) instead of one shared password. ETSI EN 303 645, provision 5.1-1, requires passwords to be unique per device or defined by the user.

**Reduce exposure and slow down guessing:** Disable unused services such as telnet, do not expose the admin interface to the internet by default, and add rate limiting or lockouts to slow down automated password guessing. See "Logical Access to Interfaces" in [NIST IR 8259A, IoT Device Cybersecurity Capability Core Baseline](https://csrc.nist.gov/publications/detail/nistir/8259a/final).
