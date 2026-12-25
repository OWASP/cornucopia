defmodule Copi.Repo.Migrations.AddDealtCardPlayOrder do
  use Ecto.Migration

  def change do
    execute "CREATE SEQUENCE dealt_card_play_order_seq AS bigint",
            "DROP SEQUENCE dealt_card_play_order_seq"

    alter table(:dealt_cards) do
      add :play_order, :bigint
    end
  end
end
