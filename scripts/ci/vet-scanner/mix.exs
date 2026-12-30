defmodule VetScanner.MixProject do
  use Mix.Project

  def project do
    [
      app: :vet_scanner,
      version: "0.1.0",
      elixir: "~> 1.18",
      deps: [{:vet_cli, "0.1.0", runtime: false}]
    ]
  end
end
