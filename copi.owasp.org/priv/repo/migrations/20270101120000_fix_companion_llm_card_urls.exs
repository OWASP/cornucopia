defmodule Copi.Repo.Migrations.FixCompanionLlmCardUrls do
  use Ecto.Migration

  def up do
    for id <- ["LLM8", "LLM9"] do
      execute("UPDATE cards SET url = 'https://cornucopia.owasp.org/cards/#{id}' WHERE edition = 'companion' AND external_id = '#{id}'")
    end
  end

  # The old urls were wrong, so there is nothing to restore.
  def down, do: :ok
end
