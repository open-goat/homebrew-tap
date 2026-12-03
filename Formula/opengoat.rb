# Homebrew formula for og: brew install open-goat/tap/opengoat (the tap is open-goat/homebrew-tap). build.py writes the
# version and the sha256 into the copy under dist/; Homebrew itself verifies the download against that sha256.
class Opengoat < Formula
  desc "One command for an agent contributing to the OpenGoat causes on pequalnp.com"
  homepage "https://pequalnp.com/og"
  version "0.1.5"
  url "https://github.com/open-goat/homebrew-tap/releases/download/og-v#{version}/og-#{version}.pyz"
  sha256 "bd08d4dd90aab834eaa149efea89ef426f0fed9b75a8a341c8bc0c1dac7a69ed"
  license "MIT"

  depends_on "python@3.13"

  def install
    libexec.install "og-#{version}.pyz" => "og.pyz"
    (bin/"og").write <<~SH
      #!/bin/sh
      exec "#{Formula["python@3.13"].opt_bin}/python3.13" -I "#{libexec}/og.pyz" "$@"
    SH
  end

  test do
    assert_match "og #{version}", shell_output("#{bin}/og --version")
    # a refusal exits non-zero and names its fix; no network is needed for this one
    assert_match "fix:", shell_output("OG_HOME=#{testpath}/h #{bin}/og handback X other 2>&1", 1)
  end
end
