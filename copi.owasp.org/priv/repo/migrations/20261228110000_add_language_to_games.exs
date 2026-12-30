defmodule Copi.Repo.Migrations.AddLanguageToGames do
  use Ecto.Migration

  def change do
    alter table(:games) do
      add :language, :string, default: "en", null: false
    end
  end
end
