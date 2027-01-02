defmodule Copi.Repo.Migrations.FixCompanionLlmCardUrls do
  use Ecto.Migration

  import Ecto.Query

  def up do
    for id <- ["LLM8", "LLM9"] do
      Copi.Repo.update_all(
        from(c in "cards", where: c.edition == "companion" and c.external_id == ^id),
        set: [url: "https://cornucopia.owasp.org/cards/#{id}"]
      )
    end
  end

  # Keep the corrected urls. They also work with the older code, and raising here would block the rollback of older migrations.
  def down, do: :ok
end
