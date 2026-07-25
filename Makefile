.PHONY: test syntax check

test:
	python3 -m unittest discover -s tests -v

syntax:
	python3 -m py_compile audio-device-toggle.py tests/test_audio_device_toggle.py

check: syntax test
