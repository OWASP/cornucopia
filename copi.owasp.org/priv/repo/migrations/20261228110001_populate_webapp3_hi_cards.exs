defmodule Copi.Repo.Migrations.PopulateWebapp3HiCards do
  use Ecto.Migration

  import Copi.CardMigration

  def change do
    add_cards_to_database(Path.join(:code.priv_dir(:copi), "/repo/cornucopia/webapp-cards-3.0-hi.yaml"), nil)
  end
end
