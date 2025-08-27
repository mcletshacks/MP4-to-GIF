# mp4 to gif formatter

This old project started off as a simple PNG to GIF formatter

Then i got bored and did what any bored dev would do rebuilt it into an MP4 to GIF converter... and then overcomplicated the absolute hell out of it

Now its bloated, overbuilt, weird af.. But guess what?

It works.
(After some FPS calc patches and mental breakdowns)

---

## Setup

1. Put your `.mp4` files into the `input` folder.
2. Incase u never used py before run that:

```
pip install -r requirements.txt
python main.py
```

Base config works fine but if youre feeling experimental for some reson:

---

## Flags

```
--input PATH        Set input folder
--output PATH       Set output folder
--tmp PATH          Set temp working folder
--threads N         Number of workers
--delay N           Delay per frame in ms
--loops N           GIF loop count (0 = infinite loop)
--optimize          Enables Pillow optimization
--strict            Exit with error if any file fails
--transp            Enable transparency processing
--redo N            Frame step (1 = keep all, 2 = every second frame)
--width N           Scale down to max width while keeping aspect ratio
```

---

## Notes

- The output goes to `/output` obviously
- During Jobs temp files are kept in `/transform_cache` unless changed
- This code assumes your MP4s are valid and if they are not the goblins inside `main.py` might choke didnt tested it yet..

---

Made by someone who likes overcomplicating simple shit cuz the "simple" gets to boring
