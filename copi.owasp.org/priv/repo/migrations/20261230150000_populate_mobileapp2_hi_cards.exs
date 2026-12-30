defmodule Copi.Repo.Migrations.PopulateMobileapp2HiCards do
  use Ecto.Migration

  import Copi.CardMigration

  def up do
    add_cards_to_database(Path.join(:code.priv_dir(:copi), "/repo/cornucopia/mobileapp-cards-2.0-hi.yaml"), nil)
  end

  # Fails without deleting anything if a game uses the cards, because dealt_cards references them.
  def down do
    execute("DELETE FROM cards WHERE edition = 'mobileapp' AND version = '2.0' AND LOWER(language) = 'hi'")
  end
end
