from ft270 import FC270, SafetyPolicy


def main() -> None:
    with FC270.open(policy=SafetyPolicy.read_only()) as camera:
        print(camera.version())
        print(camera.descriptors(refresh=True).formats)
        print(camera.config.read_status().h265)


if __name__ == "__main__":
    main()
