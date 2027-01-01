defmodule Copi.Repo.Migrations.FixCompanionLlmCardUrls do
  use Ecto.Migration

  def up do
    for id <- ["LLM8", "LLM9"] do
      execute("UPDATE cards SET url = 'https://cornucopia.owasp.org/cards/#{id}' WHERE edition = 'companion' AND external_id = '#{id}'")
    end
  end

  def down do
    raise "Irreversible rollback: the old urls of LLM8 and LLM9 were wrong, so they are not restored"
  end
end
