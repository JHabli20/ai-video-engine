# AI video engine

How I run an automated video engine that researches topics, writes scripts, produces the videos, checks them and publishes them every day, in several languages. It produces about 20 videos a day, plus posts and carousels. This page shows what it makes and how it works. The small code folder is an illustration of the engineering underneath.

## What it produces

Six kinds of video, all produced by the same engine. Click a title to open the real video where it is public.

<table>
<tr>
<td width="25%" align="center"><img src="media/gifs/01-app-tutorial-roster-en.gif" width="100%" alt="App tutorial example"><br><a href="https://www.youtube.com/shorts/m-fNb0lPX3s">App tutorial</a><br>real screen recording, English</td>
<td width="25%" align="center"><img src="media/gifs/02-toon-lesson-three-lights-en.gif" width="100%" alt="Cartoon lesson example"><br><a href="https://creatorapp.devignlb.com/learn/three-lights-for-your-live">Cartoon lesson</a><br>English</td>
<td width="25%" align="center"><img src="media/gifs/03-toon-lesson-three-lights-ar.gif" width="100%" alt="Cartoon lesson in Arabic"><br><a href="https://creatorapp.devignlb.com/ar/learn/three-lights-for-your-live">Same lesson</a><br>Egyptian Arabic</td>
<td width="25%" align="center"><img src="media/gifs/06-whats-new-trailer-en.gif" width="100%" alt="Product trailer example"><br><a href="https://www.youtube.com/shorts/0XPGD3NL5gY">Product trailer</a><br>English</td>
</tr>
<tr>
<td width="25%" align="center"><img src="media/gifs/07-ai-presenter-mix-ar.gif" width="100%" alt="AI presenter video example"><br><a href="https://www.youtube.com/shorts/C8iH8snbyls">AI presenter video</a><br>Arabic, presenter is AI-generated</td>
<td width="25%" align="center"><img src="media/gifs/08-hook-checklist-ar.gif" width="100%" alt="Hook and checklist example"><br><a href="https://www.youtube.com/shorts/0evNXMJ-TsQ">Hook and checklist tip</a><br>Arabic, presenter is AI-generated</td>
<td width="25%" align="center"><img src="media/gifs/04-kinetic-promo-mix1-en.gif" width="100%" alt="Kinetic promo film, English"><br>Kinetic promo film<br>English</td>
<td width="25%" align="center"><img src="media/gifs/05-kinetic-promo-mix1-ar.gif" width="100%" alt="Kinetic promo film, Arabic"><br>Same film, Arabic<br>mirrored layout</td>
</tr>
</table>

The promo film in the last two cells exists in 27 languages. Each language has its own script and voice.

## How it works

1. **Topics.** Ideas come from a researched bank, each written as a plain, direct hook.
2. **Script.** A script writer turns each idea into a short script: hook, problem, turn, proof, one closing action.
3. **Languages.** The script is translated for each language and region, then checked by a text lint (banned words, no invented numbers, platform wording rules).
4. **Scenes.** Made one of three ways: an AI presenter made with HeyGen, a cartoon lesson with fictional characters, or a real recording of the app timed to the narration.
5. **Voice.** ElevenLabs voices, with brand names respelled so they sound right in each language.
6. **Render.** HyperFrames assembles scenes, captions, graphics and sound, and renders in the cloud.
7. **Checks.** Every render passes a length window, loudness and true peak, a speech model that reads the voice back and compares it to the script, a check that the brand word is actually heard, the text lint on the on-screen text, and a frame review.
8. **Retry or hold.** A video that fails is retried once and then held back. New formats get a human look before they enter the queue.
9. **Schedule and publish.** Finished videos go into a queue with a caption, cover and language, are booked into a daily calendar per region, and are published to TikTok, Instagram, Facebook and YouTube.

## About the code in this repo

`skeleton/` is a small, working illustration of the engineering part of the engine: a job queue, retries, resumable runs, quality gates and a daily publish job, with every model call stubbed so it runs offline. It is not the production code. See [skeleton/README.md](skeleton/README.md) to run it.

The videos and GIFs above come from public channels and demo data. AI presenters are synthetic and are labelled as such.
