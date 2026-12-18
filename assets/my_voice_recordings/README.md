# Voice training recordings

In OBS select profile `Voice Training WAV` and scene `Voice Training - WAV`.
Click Start Recording, read your English script, then click Stop Recording.
Files are saved here as `voice-YYYY-MM-DD_hh-mm-ss.wav`.

Recording is audio-only, 48 kHz, 16-bit PCM WAV, stereo. The dedicated
`Voice Training Microphone` source captures the laptop microphone without OBS
filters. Desktop Audio and the original Mic/Aux input are muted to keep the
recording mix clean. The picture being black is expected.

Use headphones if playing prompts. Aim for speech peaks around -12 to -6 dB
on the OBS meter, avoiding the red zone. Save the exact text you read alongside
each session. Training preprocessing can downmix and resample the originals.

`_setup_tests/` contains setup verification files; exclude these from training.
The previous output settings remain available in the `Untitled` OBS profile.
