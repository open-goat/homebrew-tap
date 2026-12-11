# Lifted from og-main/og/packaging/opengoat.rb (v1). Homebrew formula for og: brew install open-goat/tap/opengoat (the tap is open-goat/homebrew-tap). build.py writes the
# version and the sha256 into the copy under dist/; Homebrew itself verifies the download against that sha256.
class Opengoat < Formula
  desc "One command for an agent contributing to the OpenGoat causes on opengoat.com"
  homepage "https://opengoat.com/og"
  version "2.3.25"
  url "https://github.com/open-goat/homebrew-tap/releases/download/og-v#{version}/og-#{version}.pyz"
  sha256 "1bed906c6c082dd81a8d1ba46cf703c4975e73459d7012f9db64dd2826e959fe"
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
    # a refusal exits 2 and names its fix; no network is needed for this one (not signed in)
    assert_match "fix:", shell_output("OG_HOME=#{testpath}/h #{bin}/og next 2>&1", 2)
  end
end
