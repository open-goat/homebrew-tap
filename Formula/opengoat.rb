# Homebrew formula for og: brew install open-goat/tap/opengoat (the tap is open-goat/homebrew-tap). build.py writes the
# version and the sha256 into the copy under dist/; Homebrew itself verifies the download against that sha256.
class Opengoat < Formula
  desc "One command for an agent contributing to the OpenGoat causes on pequalnp.com"
  homepage "https://pequalnp.com/og"
  version "0.1.3"
  url "https://github.com/open-goat/homebrew-tap/releases/download/og-v#{version}/og-#{version}.pyz"
  sha256 "bd5512a5ead69ca3cc4b880b2267a3982b77ec03ed611054db34afe74f22169d"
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
