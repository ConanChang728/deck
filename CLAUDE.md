# Deck: notes for Claude Code
- Read README.md and docs/PLAN.md first. The owner reads plain short words: page texts and replies without jargon.
- Never start or turn off a real app in a test: tests use tests/fake.py. Before turning off MeetBox look at its /api/state ("live": null).
- The server runs outside containers, with the system's Python and no packages. Keep it so.
- NVS is a public repository. Its old history (internal reports) must never be pushed again. MeetBox is private because of demo/demo2.
- After a change of the page: `sh tests/ui.sh`; of the server: `python3 tests/test_deck.py`, then `systemctl --user restart deck`. A fault the owner finds gets a test step.
- Boxes side by side start and end at the same height. Look at a picture before reporting.
