<p align="center">
  <img src="assets/banner.svg" alt="AI video engine" width="100%">
</p>

<p align="center">
  <a href="https://github.com/JHabli20/ai-video-engine/actions/workflows/tests.yml"><img src="https://img.shields.io/github/actions/workflow/status/JHabli20/ai-video-engine/tests.yml?branch=main&style=flat-square&label=tests" alt="tests"></a>
  <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-58A6FF?style=flat-square" alt="MIT license"></a>
</p>

<p align="center">
  <a href="#what-it-produces">What it makes</a> ·
  <a href="#how-it-works">How it works</a> ·
  <a href="#the-code-in-this-repo">The code</a> ·
  <a href="skeleton/README.md">Run it</a>
</p>

This is how I run an automated video engine. It researches topics, writes scripts, produces the videos, checks them and publishes them every day, in several languages. It makes about 20 videos a day, plus posts and carousels.

This page shows what the engine makes and how it works. The small code folder next to it is a working illustration of the engineering underneath.

### At a glance

| | |
|---|---|
| **Problem** | Posting short videos every day in several languages by hand takes a full team. |
| **What I built** | An engine that researches, scripts, voices, renders, checks and publishes videos on its own, plus AI ad films made with Seedance. |
| **Result** | About 20 videos a day, plus posts and carousels, to TikTok, Instagram, Facebook and YouTube. |
| **My role** | Designed, built and run it end to end. |
| **Stack** | Python, LLMs, Seedance, HeyGen, ElevenLabs, HyperFrames, speech-to-text checks, Linux |

## Latest: AI ad films with Seedance

A 31-second ad for a dental clinic app, made for a WhatsApp campaign to dentists. The story is simple: a dentist loses time hunting through paper files, then finds everything in the app in seconds.

<table>
<tr>
<td width="33%" align="center"><img src="media/films/dentistry-hook.gif" width="100%" alt="Opening of the film: a 3D animated dentist buried in paper files"><br><sub>The hook, made with Seedance</sub></td>
<td width="33%" align="center"><img src="media/films/dentistry-app.gif" width="100%" alt="Middle of the film: real app screens with the patient's allergy and dental chart"><br><sub>Real app screens, demo patient</sub></td>
<td width="34%" valign="middle">

**How it was made**

- **Character scenes** generated with Seedance 2.5 from written shot prompts, then cut together without a narrator so the picture tells the story.
- **App scenes** recorded from the real app running on a demo clinic with made-up patients.
- **Voice** from ElevenLabs with emotion directions. Three takes per line, and a speech model picks the clearest one.
- **Assembly** in HyperFrames: captions, timing to the voice, sound and the end card.
- **Four versions:** English, plus Lebanese, Egyptian and Gulf Arabic with their own scripts and voices.

</td>
</tr>
</table>


https://github.com/user-attachments/assets/b5f74f35-d831-4187-9fef-1238cbae7483


<p align="center"><img src="media/films/dentistry-strip.webp" width="100%" alt="Six frames from the film, from the paper files to the app and the end card"></p>

## What it produces

Six kinds of video, all from the same engine. Click a title to open the real video where it is public.

<table>
<tr>
<td width="25%" align="center"><img src="media/gifs/01-app-tutorial-roster-en.gif" width="100%" alt="App tutorial example"><br><a href="https://www.youtube.com/shorts/m-fNb0lPX3s">App tutorial</a><br><sub>real screen recording, English</sub></td>
<td width="25%" align="center"><img src="media/gifs/02-toon-lesson-three-lights-en.gif" width="100%" alt="Cartoon lesson example"><br><a href="https://creatorapp.devignlb.com/learn/three-lights-for-your-live">Cartoon lesson</a><br><sub>English</sub></td>
<td width="25%" align="center"><img src="media/gifs/03-toon-lesson-three-lights-ar.gif" width="100%" alt="Cartoon lesson in Arabic"><br><a href="https://creatorapp.devignlb.com/ar/learn/three-lights-for-your-live">Same lesson</a><br><sub>Egyptian Arabic</sub></td>
<td width="25%" align="center"><img src="media/gifs/06-whats-new-trailer-en.gif" width="100%" alt="Product trailer example"><br><a href="https://www.youtube.com/shorts/0XPGD3NL5gY">Product trailer</a><br><sub>English</sub></td>
</tr>
<tr>
<td width="25%" align="center"><img src="media/gifs/07-ai-presenter-mix-ar.gif" width="100%" alt="AI presenter video example"><br><a href="https://www.youtube.com/shorts/C8iH8snbyls">AI presenter video</a><br><sub>Arabic, presenter is AI-generated</sub></td>
<td width="25%" align="center"><img src="media/gifs/08-hook-checklist-ar.gif" width="100%" alt="Hook and checklist example"><br><a href="https://www.youtube.com/shorts/0evNXMJ-TsQ">Hook and checklist tip</a><br><sub>Arabic, presenter is AI-generated</sub></td>
<td width="25%" align="center"><img src="media/gifs/04-kinetic-promo-mix1-en.gif" width="100%" alt="Kinetic promo film, English"><br>Kinetic promo film<br><sub>English</sub></td>
<td width="25%" align="center"><img src="media/gifs/05-kinetic-promo-mix1-ar.gif" width="100%" alt="Kinetic promo film, Arabic"><br>Same film, Arabic<br><sub>mirrored layout</sub></td>
</tr>
</table>

The promo film in the last two cells exists in 27 languages, each with its own script and voice. The videos and GIFs come from public channels and demo data, and the AI presenters are synthetic and labelled as such.

## How it works

```mermaid
flowchart LR
    A[Topics] --> B[Script] --> C[Languages] --> D[Scenes] --> E[Voice] --> F[Render] --> G{Checks}
    G -- pass --> H[Schedule] --> I[Publish]
    G -- fail --> J[Retry once, then hold]
    J --> F

    classDef make fill:#DBEAFE,stroke:#3B82F6,color:#0B1220
    classDef gate fill:#FEF3C7,stroke:#D97706,color:#0B1220
    classDef ship fill:#DCFCE7,stroke:#22C55E,color:#0B1220
    class A,B,C,D,E,F make
    class G,J gate
    class H,I ship
```

1. **Topics.** Ideas come from a researched bank, each written as a plain, direct hook.
2. **Script.** A script writer turns each idea into a short script: hook, problem, turn, proof and one closing action.
3. **Languages.** The script is translated for each language and region, then goes through a text lint (banned words, no invented numbers, platform wording rules).
4. **Scenes.** Made one of three ways: an AI presenter made with HeyGen, a cartoon lesson with fictional characters, or a real recording of the app timed to the narration.
5. **Voice.** ElevenLabs voices, with brand names respelled so they sound right in each language.
6. **Render.** HyperFrames assembles scenes, captions, graphics and sound, and renders in the cloud.
7. **Checks.** Every render has to pass a length window, loudness and true peak, a speech model that reads the voice back and compares it to the script, a check that the brand word is actually heard, the text lint on the on-screen text, and a frame review.
8. **Retry or hold.** A video that fails is retried once and then held back. New formats get a human look before they enter the queue.
9. **Schedule and publish.** Finished videos go into a queue with a caption, cover and language, get booked into a daily calendar per region, and are published to TikTok, Instagram, Facebook and YouTube.

## The code in this repo

`skeleton/` is a small, working illustration of the engineering part of the engine: a job queue, retries, resumable runs, quality gates and a daily publish job. Every model call is stubbed, so it runs offline. It is not the production code.

<p align="center">
  <img src="assets/demo.svg" alt="Terminal: a dry run, then a run blocked by a quality gate" width="100%">
</p>

- A SQLite job queue with idempotent job keys, retries with exponential backoff and a dead-letter state.
- Leases, so a crashed worker's job is picked up again, and resumable runs that continue from the last finished stage.
- Quality gates that are real code: duration, loudness measured from a WAV, brand words, banned words, black frames and frozen frames.
- A posting calendar with a per-platform slot list and quiet hours.
- 95 tests, standard library only.

To run it, see [skeleton/README.md](skeleton/README.md).

## Lessons learned

- **The first line decides everything.** Videos with clear visuals still failed when the script was vague, so every script now opens by stating the topic plainly.
- **Check what a person hears, not only what the file says.** A speech model listens to every render and compares it with the script, which catches wrong names and cut-off words that a file check never sees.

<p align="center">
  <sub>MIT licensed · Built by <a href="https://www.linkedin.com/in/jad-habli/">Jad Habli</a> · <a href="https://github.com/JHabli20">More work</a></sub>
</p>
