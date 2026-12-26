+++
repository = "https://github.com/opencv/opencv_zoo"
registry = ""
feeds = []
publisher = "OpenCV's model zoo"
license = "MIT (YuNet) / Apache-2.0 (SFace)"
reviewed = "48b10fa505aeb51fbd127fc60a5c660040e823b7"
checked = 2026-12-20
+++
From OpenCV's model zoo (since 2021-07, 1,187 stars, Apache-2.0), commit `48b10fa5` (main on 2026-10-20), through
GitHub's LFS host `media.githubusercontent.com`.

- **YuNet** (finds faces, with five landmarks): `face_detection_yunet_2026may.onnx`, 229,738 bytes, SHA-256
  `ebafce4e3c118d6554634be5c27ab333b4c047a9a8c3faf1d7cf93101c22f0f0`, 2026-05-22. MIT (Shiqi Yu). WIDER Face AP 0.884
  / 0.866 / 0.750; faces of about 10 to 300 px.
- **SFace** (a 128-number fingerprint of a face): `face_recognition_sface_2021dec.onnx`, 38,696,353 bytes, SHA-256
  `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79`, 2022-01-06. Apache-2.0 (Yaoyao Zhong;
  MobileFaceNet). Trained on public celebrity face sets; which one is not confirmed.
- Model files have no OSV entries; their risk is a malicious file.
