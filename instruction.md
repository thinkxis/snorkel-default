There's a small service stack defined as systemd-style unit files in /app/units — a database, a cache warmer, and an API. We're running them under a lightweight init harness at /app/miniinit.py instead of real systemd (long story, has to do with container privileges), but it respects standard unit file directives like After=, Requires=, and Type=.

Right now if you boot the stack with `python3 /app/miniinit.py boot`, the API and cache warmer usually come up "active" but they've actually silently crashed — they depend on the previous service being fully ready, not just started, and the current unit files don't express that correctly.

Fix the unit files in /app/units so that across repeated cold boots, the database, cache warmer, and API always come up cleanly in the right order, with each one only starting once the previous one has genuinely finished initializing. Don't touch the service scripts in /app/services — they're already correct.
