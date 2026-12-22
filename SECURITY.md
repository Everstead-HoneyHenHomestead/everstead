# Security

Everstead handles passwords, administrator actions and your network settings, so security
reports are very welcome.

## Reporting a problem

Email **support@honeyhenhomestead.com** with "Security" in the subject. Please include:

- what you found and how to reproduce it;
- the Everstead version (`apt policy everstead` shows it) and your Linux system;
- whether you think it is already being used.

Please don't open a public issue for a security problem until it is fixed. You'll get a
reply within 7 days. Once a fix is out, we're happy to credit you if you like.

## What counts

Especially: anything that lets Everstead's root helper do more than its fixed list of
actions, any way to run a command through Everstead without an approval card, anything
that exposes vault contents or passwords (in logs, history, the clipboard or crash
output), and any network use that Everstead didn't tell you about.

## Supported versions

Only the latest release gets security fixes.
