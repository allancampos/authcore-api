# Security decisions

What this API protects against, how, and what it does not cover.

## Passwords

- **Argon2id** with 64 MiB of memory, three passes and four lanes, which are the defaults of
  `argon2-cffi`. The memory cost makes guessing expensive on graphics cards.
- **At least 15 characters and no rules about symbols.** This follows NIST SP 800-63B for
  logins without a second factor. The maximum is 128.
- Changing or resetting a password ends every session and sends an email.
- Changing the password and deleting the account require the current password, so a stolen
  access token is not enough.

## Tokens

| Token | Lasts | Stored as |
| --- | --- | --- |
| Access token (JWT, HS256) | 15 minutes | Not stored; it names a session that is |
| Refresh token (random) | 7 days, at most 30 days after login | SHA-256 hash |
| Email verification (random) | 24 hours | SHA-256 hash |
| Password reset (random) | 30 minutes | SHA-256 hash |

- **Logout is immediate.** Every request checks the session in the database. A JWT alone would
  stay valid until it expires.
- **Refresh tokens work once.** If one is used again, two parties hold it, and one may be a
  thief. The session ends for both. One atomic `UPDATE` marks a token as used, so two
  simultaneous requests cannot both succeed.
- **There is no grace period.** A client that sends the same refresh token twice, for example
  from two tabs, is logged out. Clients must refresh one at a time.
- **SHA-256 is enough for random tokens.** They have 256 random bits, so guessing is hopeless.
  Passwords are not random and need Argon2.
- **The role is not in the token.** It is read from the database, so taking away admin rights
  works at once.
- Emailed tokens work once, and only the newest one of each kind works.

## Who has an account

Registration, login and password reset reply the same way whether or not the address has an
account. The work that would take longer for a real account happens in both cases, or after the
reply has been sent. The owner of an existing address learns about a new registration by email.

## Rate limits

Counted in Redis, so all copies of the API share them. The answer is `429` with `Retry-After`.

| Action | Per IP address | Per account |
| --- | --- | --- |
| Register | 20 per hour | 5 per hour |
| Log in | 20 per minute | 10 per 15 minutes |
| Forgot password | 20 per hour | 3 per hour |
| Refresh, log out, verify, reset | 60 per minute | |
| Change password, delete account | | 10 per 15 minutes |

An IPv6 customer usually has a whole /64 network, so that counts as one address. Email
addresses are hashed before they are used as keys.

If Redis is down, requests are allowed and an error is logged. The alternative would lock out
every user whenever Redis fails.

## Access to data

- Routes for your own account take no user id. The user comes from the access token, so there
  is no id to change.
- The admin check sits on the whole admin router, so a new admin route is protected from the
  start.
- Requests with unknown fields are refused, so nobody can add `"role": "admin"`.
- Replies list their fields explicitly. The password hash is not among them.
- The first admin is created by a command on the server, never through the API.

## Errors, logs and settings

- Unexpected errors reply `500` without details. The full error goes to the log.
- Validation errors never repeat the rejected value, which could be a password.
- Logs contain no passwords or tokens. Database errors are logged without the values of the
  query. An email address can still appear when a mail server names it in an error.
- The API refuses to start with a short signing key, with `*` as an allowed origin, or, in
  production, without HTTPS links and encrypted email.
- The container runs as an unprivileged user who cannot change the code.

## Known limits

- **No second factor.** Adding one would be the most valuable next step.
- **Confirming someone else's registration.** A stranger can register your address with their
  own password. If you then open the link in that email, the account has their password. The
  email warns about this, and a password reset removes the stranger. Asking for the password
  during verification would close the gap.
- **Locking a login.** Anyone who knows an address can use up its 10 login attempts and block
  its owner for up to 15 minutes. This is the price of a limit per account.
- **The last admin.** Two admins who demote each other at the same moment can leave none. The
  server command creates a new one.
- **Compromised passwords.** Passwords are not compared with lists of leaked ones.
- **Request size.** The API does not limit the size of a request body. Set a limit in the proxy.
- **One signing key.** Replacing `JWT_SECRET_KEY` makes current access tokens invalid. Clients
  recover by using their refresh token.
