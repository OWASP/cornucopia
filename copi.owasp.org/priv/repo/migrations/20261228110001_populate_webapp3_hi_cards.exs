defmodule Copi.Repo.Migrations.PopulateWebapp3HiCards do
  use Ecto.Migration

  import Copi.CardMigration

  def up do
    add_cards_to_database(Path.join(:code.priv_dir(:copi), "/repo/cornucopia/webapp-cards-3.0-hi.yaml"), nil)
  end

  # Fails without deleting anything if a game uses the cards, because dealt_cards references them.
  def down do
    execute("DELETE FROM cards WHERE edition = 'webapp' AND version = '3.0' AND language = 'hi'")
  end
end
