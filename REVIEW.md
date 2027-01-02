# Review: first cut

DRAFT. Not published. Numbers are measured from the rendered file.

## Numbers

- Length: 8:04
- Shots: 30 (average 16.1 s, median 13.6 s, longest 65.5 s at 0:13)
- Shots over 7 s: 23
- Motion score: 3.26 (by minute: [0.89, 4.55, 2.06, 3.32, 2.83, 3.52, 3.5, 6.21, 0.0])
- Brightness: 37.7 of 255; near black 19.6% of the time
- Frozen stretches (2 s or more): [{'at': '0:56', 'seconds': 2.0}, {'at': '1:53', 'seconds': 6.0}, {'at': '1:59', 'seconds': 2.5}, {'at': '3:35', 'seconds': 2.5}, {'at': '5:02', 'seconds': 3.5}, {'at': '5:06', 'seconds': 2.0}, {'at': '5:14', 'seconds': 2.5}, {'at': '6:17', 'seconds': 3.5}, {'at': '6:21', 'seconds': 2.5}, {'at': '6:24', 'seconds': 4.0}, {'at': '6:29', 'seconds': 2.0}, {'at': '7:58', 'seconds': 5.5}]
- Loudness: -16.4 LUFS, peak -4.5 dB, range 3.8 LU
- Pauses over 0.7 s: 1 (longest 1.41 s)
- Speaking speed: 112 words a minute

## Targets missed

- average shot 16.1 s (target 3-5)
- longest shot 65.5 s at 0:13 (target 7)
- motion score 3.26 (target 6 or more)
- speaking speed 112 words a minute (target 125-135)
- 20% of the time is near black
- 12 frozen stretch(es) of 2 s or more

## Second opinion (Gemini; check each claim against the frames)

- Model: gemini-3.5-flash
- Summary: The explainer video suffers from severe stock footage mismatches throughout, including ducks in a puddle, Mount Fuji representing Mount Everest, a cat playing with a toy during corporate acquisition commentary, and the flag of India displayed during a discussion on Nepal's telecom regulator. The audio narration and editing rhythm are otherwise clear, but the visual selection heavily degrades the credibility of the video.
- Scores: {'picture_match': 1, 'voice_naturalness': 4, 'pace': 4, 'visual_quality': 3}

- 01:22-01:43 [picture_mismatch, severity 3] said: A new competitor Spice Nepal introduced Mero Mobile service | shown: Ducks splashing and paddling in a muddy puddle | Footage of ducks in a mud puddle is completely unrelated to the entry of a new mobile network operator.
- 02:14-02:28 [picture_mismatch, severity 3] said: Ncell expanded 3G coverage to the Mount Everest region | shown: Mount Fuji in Japan reflected in Lake Kawaguchiko | Mount Fuji is shown on screen while the narration specifically discusses Mount Everest and the Everest region of Nepal.
- 02:59-03:16 [picture_mismatch, severity 2] said: Competitors like United Telecom, Hello Mobile, and Smart Cell lost their telecom licenses | shown: Aerial footage of a combine harvester harvesting wheat in a field | Agricultural field harvesting visuals have no thematic connection to corporate telecom license revocations.
- 04:42-04:51 [picture_mismatch, severity 2] said: Axiata took the tax dispute to an international tribunal | shown: A woman organizing paper folders inside an elementary school classroom | An elementary classroom setting is inappropriate context for international legal arbitration.
- 05:17-05:21 [picture_mismatch, severity 3] said: An 80 percent stake was sold for 50 million dollars to Satish Lal Acharya | shown: A domestic cat playing with a plastic toy on the floor | B-roll of a cat playing with a toy is shown during commentary on a major international telecom buy-out.
- 06:43-06:56 [picture_mismatch, severity 3] said: Nepal's regulator has not yet recognized Ncell's new owner | shown: The national flag of India waving on a flagpole | The national flag of India is shown when discussing Nepalese government regulations and Nepalese telecom operations.

## Files

- grid_01..09.jpg: one frame every 2 s
- shots_01..04.jpg: start, middle and end of every shot
- preview.mp4: 480p draft
