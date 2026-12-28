defmodule Copi.Repo.Migrations.AddSuitIdToCards do
  use Ecto.Migration

  import Ecto.Query

  # The migrations that load cards use the Card schema, so this column has to exist before they run
  # and until they are rolled back. That is why this migration is dated right after create_cards.
  def up do
    alter table(:cards) do
      add :suit_id, :string
    end

    flush()

    [:code.priv_dir(:copi), "repo/cornucopia/*-cards-*.yaml"]
    |> Path.join()
    |> Path.wildcard()
    |> Enum.each(&set_suit_ids/1)
  end

  def down do
    alter table(:cards) do
      remove :suit_id, :string
    end
  end

  defp set_suit_ids(path) do
    %{"meta" => meta, "suits" => suits} = YamlElixir.read_from_file!(path)

    for suit <- suits do
      repo().update_all(
        from(c in "cards",
          where:
            c.edition == ^meta["edition"] and c.version == ^meta["version"] and
              c.language == ^meta["language"] and
              fragment("lower(?)", c.category) == ^String.downcase(suit["name"]) and
              is_nil(c.suit_id)
        ),
        set: [suit_id: suit["id"]]
      )
    end
  end
end
