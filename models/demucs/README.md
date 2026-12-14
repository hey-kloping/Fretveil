# Six-source band model

The band installer downloads the unmodified [HTDemucs six-source checkpoint](https://dl.fbaipublicfiles.com/demucs/hybrid_transformer/5c90dfd2-34c22ccb.th) from [Demucs](https://github.com/facebookresearch/demucs/blob/main/demucs/remote/htdemucs_6s.yaml). See the project's [MIT license](LICENSE). Fretveil verifies its full SHA-256 before loading it. The model estimates drums, bass, guitar, piano, vocals and other sounds. Fretveil uses the guitar stereo image for two parts and mixes the piano with some of the residual signal to include electric keys. That channel may contain other instruments.

The model remains local. Rebuild using the steps in [the guide](../../README.md).
