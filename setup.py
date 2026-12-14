from setuptools import Distribution, setup


class ReleaseDistribution(Distribution):
    def parse_config_files(self, *args, **kwargs):
        super().parse_config_files(*args, **kwargs)
        # Use the configured version for package metadata and leave the checkout README intact.
        repository = self.metadata.project_urls["Repository"]
        tag = f"v{self.metadata.version}"
        raw = repository.replace("github.com/", "raw.githubusercontent.com/", 1)
        self.metadata.long_description = (
            self.metadata.long_description.replace(
                "](docs/assets/README.md)",
                f"]({repository}/blob/{tag}/docs/assets/README.md)",
            )
            .replace("](docs/assets/", f"]({raw}/{tag}/docs/assets/")
        )


setup(distclass=ReleaseDistribution)
