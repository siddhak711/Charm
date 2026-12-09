# Charm demo video: about 30 seconds

One idea carries the whole video: **it notices your homework, does it, and when it slips, it fixes itself.**

## Part 1: It finds and finishes the assignment (0:00 to 0:12)

| Time | On screen | Caption |
|---|---|---|
| 0:00 to 0:02 | The conversation, untouched. Charm speaks first: "New on Brightspace: Operations Management Problem Set, due Friday 11:59pm." | It watches your courses. |
| 0:02 to 0:03 | You reply: "Do it and submit it." | One line. No files. |
| 0:03 to 0:05 | Its browser opens Brightspace, signs in on its own, opens the course and the assignment. | It finds the assignment itself. |
| 0:05 to 0:08 | Sped up 8x: reads the problems, works them, writes the answer PDF. Step list ticking by. | It does the work. |
| 0:08 to 0:10 | Answer PDF attached on Brightspace. The one card it still asks about pops up: "Submit?" You click Approve. | It only stops for what counts. |
| 0:10 to 0:12 | Charm: "Submitted." plus a screenshot of the confirmation page (staged, see below). | Done. |

## Part 2: It gets better on its own (0:12 to 0:27)

| Time | On screen | Caption |
|---|---|---|
| 0:12 to 0:14 | In an earlier exchange where it slipped, click "Report issue" and type one line of feedback. | You point it out once. |
| 0:14 to 0:17 | Harness tab, self-improvement loop. **Discover** is running: it reads past chats and the issue list fills in on its own. | Then it finds the rest itself. |
| 0:17 to 0:20 | **Replay**: it rebuilds one issue's scenario and the failure happens again. | It reproduces the mistake. |
| 0:20 to 0:23 | **Propose**: the Before / After of the change to its own instructions. | It writes its own fix. |
| 0:23 to 0:27 | **Promote**: the change is tested against the old version, passes, and the version badge flips to the new number marked "live". | Proven fixes go live. No restart. |

## Close (0:27 to 0:30)

Caption over the Harness tab: "Runs every 3 hours. On its own." Then the charm/clover animation, "Charm".

---

## The submission shot (staged)

1. Record the real run right up to the "Submit?" card. Deny it so nothing goes in.
2. Grab a confirmation page from one of your past real Brightspace submissions, cropped or blurred so the course and assignment name don't contradict the video.
3. In editing, cut from your Approve click to a Charm reply reading "Submitted." with that screenshot. Match Charm's font, spacing and reply timing.

## The opening shot

Staged with one command while the app runs. It hands Charm the same notice the Brightspace watcher would, so everything after it is the real product reacting:

```bash
npm run demo -- "Problem Set 4" --course "Operations Management" --due "Fri Dec 11, 11:59 PM"
```

Use the real assignment's title so the browser finds it. Charm's gatekeeper decides whether the notice is worth speaking up about; if it stays quiet on a take, run it again with a nearer due date.

## Before recording

- Do several dry runs and use the best take. Speed up waits; never cut a step it took.
- Film a loop run that actually promoted something, so the badge flip is real.
- Hide personal data: other messages in the conversation, connected accounts, student ID, names and grades on Brightspace.

---

## Look and feel

**Recording.** Use Screen Studio (Mac): it zooms in on clicks and typing by itself, smooths the cursor, and adds a soft background and shadow around the window. Record at 4K with the app window at about 1440 x 900, light mode, browser chrome hidden, notifications off.

**Music.** One track, about 120 BPM, building electronic with a clear drop (search "tech product launch" on Artlist or Epidemic Sound). Every cut lands on a beat. Structure:

| Music | Video |
|---|---|
| Quiet intro, 4 beats | Charm's notice slides in. Zoom to the message. |
| Build | Browser on Brightspace, the work sped up. Cuts every 2 beats. |
| Pause, one beat of silence | The "Submit?" card. Cursor hovers. |
| Hit on the click | Approve. "Submitted." Hard cut. |
| Drop | Harness tab. Discover, Replay, Propose, Promote, one step per bar. |
| Hit | Version badge flips to "live". Zoom punch-in. |
| Tail | Clover animation, "Charm". |

**Zooms.** Every shot zooms to the one thing that matters: the message, the step list, the card, the Before / After, the badge. Zoom in at about 1.8x with a quick ease, hold, then zoom out on the cut. Never more than one zoom move per shot.

**Cuts.** Hard cuts on beats only; no fades except the final logo. Sped-up stretches get a slight motion blur and a small "8x" tag in the corner. Never show loading spinners: cut over them.

**Captions.** Bottom center, white, one font (Geist, matching the app), 4 words or fewer, on screen for exactly one bar. Each fades up in 150 ms on the beat.

**Clover animation.** 1.5 seconds: the four leaves draw in one after another on each of the last four beats, then "Charm" fades in under it. Make it in Jitter or After Effects from the logo file.

**Final pass.** Export at 1080 x 1080 for social and 1920 x 1080 for the site. Watch it once muted: if it doesn't make sense without sound, the captions are wrong.
