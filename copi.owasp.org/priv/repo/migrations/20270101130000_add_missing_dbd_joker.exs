defmodule Copi.Repo.Migrations.AddMissingDbdJoker do
  use Ecto.Migration

  import Copi.CardMigration

  # Cards that are already saved are skipped, so this only adds the missing Joker (JOB).
  def up do
    add_cards_to_database(Path.join(:code.priv_dir(:copi), "/repo/cornucopia/dbd-cards-1.0-en.yaml"), nil)
  end

  # Keep JOB. It also works with the older code, and raising here would block the rollback of older migrations.
  def down, do: :ok
end
