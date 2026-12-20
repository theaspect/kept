# People

An extension that finds the faces in your stored pictures and groups them into people, as photo apps do. You name
a person, merge two groups that are one person, and take a face out of a group it does not belong to. Everything
happens on your PC: no picture, face or name is sent anywhere.

[Back to the main README](../../../../README.md)

## Turning it on

It is off until you turn it on: faces are biometric data. The setup guide offers it (its step *Photos, videos and
search*: one switch, the download included; `kept setup offer people`), or later:

1. **Settings > Data and models:** download **Faces** (59 MB: two face models and ONNX Runtime, each checked
   against its pinned SHA-256).
2. **Settings > People:** switch on *Find people in pictures*.

The offline steps then look at every stored picture, in the background or when you run them (`kept steps run`).
About 0.05 seconds a picture, on two processor threads, so the PC stays usable.

## The People page

**🧑 People** in the menu (`/people`) lists each person seen in two pictures or more, the most seen first. Faces
seen once are counted below the list.

- **Merge:** tick two people or more, then *Merge into one*. A name among them is kept.
- **A person:** click it to see its faces, the largest first. Each face opens its message.
  - *Save the name*: names the person.
  - *Hide*: moves the person under *Hidden* at the end of the list (*Show* brings it back).
  - *Not them*: takes that face out of the person.
  - *Move to…*: puts that face with a person you named.

Your names, merges and moves are kept in the archive (backed up), so they stay when the faces are grouped again.

## Commands

| Command | What it does |
| --- | --- |
| `kept people list` | the people seen in two pictures or more, the most seen first, with their keys |
| `kept people name KEY NAME` | name a person |
| `kept people merge KEY KEY...` | several people as one; the first one's name is kept |
| `kept people hide KEY`, `kept people show KEY` | list a person under *Hidden*, or with the others again |

## How it works

| Part | What it does |
| --- | --- |
| Windows' picture decoders | decode each picture, turned upright by its EXIF orientation, its longer side at most 1,280 pixels |
| YuNet (OpenCV, MIT) | finds the faces, and the eyes, nose and mouth corners of each |
| SFace (OpenCV, Apache-2.0) | makes a fingerprint of each face, turned upright on those points: 128 numbers |
| ONNX Runtime 1.32.0 (Microsoft, MIT) | runs both models on the processor. Its usage reports to Microsoft are switched off |

A new face joins the group it is most alike, when the likeness is at least *Grouped as one person from*; otherwise
it starts a group of its own.

## Settings

Settings > 🧑 *People*:

| Setting | Default |
| --- | --- |
| Find people in pictures | off |
| Grouped as one person from | 0.45: higher makes fewer wrong faces and more groups to merge by hand. A change groups every face again; your names, merges and moves stay |
| Smallest face (advanced) | 40 pixels: smaller faces are passed over |
| Processor threads (advanced) | 2 |

## What it sends outside this PC

Nothing while it runs. Downloading the Faces model reaches GitHub (the OpenCV model zoo and Microsoft's ONNX Runtime
release), once.
