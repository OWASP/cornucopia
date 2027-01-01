defmodule Copi.Repo.Migrations.AddMissingDbdJoker do
  use Ecto.Migration

  import Copi.CardMigration

  # Cards that are already saved are skipped, so this only adds the missing Joker (JOB).
  def up do
    add_cards_to_database(Path.join(:code.priv_dir(:copi), "/repo/cornucopia/dbd-cards-1.0-en.yaml"), nil)
  end

  def down do
    raise "Irreversible rollback: the added Joker (JOB) is not removed"
  end
end
