module.exports = {
  extends: ["@commitlint/config-conventional"],
  // The parser, spelled out rather than taken from the preset, so a header
  // marked breaking with `!` (`feat!: ...`, `build(deps)!: ...`) parses.
  // config-conventional 21 names its parser in a form the commitlint 19 that
  // `wagoid/commitlint-github-action@v6` bundles does not load; that commitlint
  // then falls back to a parser without `!`, and every breaking commit failed
  // with "type may not be empty". python-semantic-release reads the `!` as a
  // major release (pyproject.toml), so it is the marker a breaking change
  // carries in its pull request title, which a squash merge makes the commit.
  parserPreset: {
    parserOpts: {
      headerPattern: /^(\w*)(?:\((.*)\))?!?: (.*)$/,
      breakingHeaderPattern: /^(\w*)(?:\((.*)\))?!: (.*)$/,
      headerCorrespondence: ["type", "scope", "subject"],
      noteKeywords: ["BREAKING CHANGE", "BREAKING-CHANGE"],
      issuePrefixes: ["#"],
    },
  },
  rules: {
    "body-max-line-length": [0, "always", 0], // Disable line length checking for the body
    "body-max-length": [0, "always", Infinity], // Disable total body length checking
    "header-max-length": [0, "always", 0], // Disable header length checking
    "footer-max-line-length": [0, "always", 0], // Disable line length checking for the footer
    "footer-max-length": [0, "always", Infinity], // Disable total footer length checking
  },
};
