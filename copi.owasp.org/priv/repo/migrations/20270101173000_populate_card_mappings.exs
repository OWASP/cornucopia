defmodule Copi.Repo.Migrations.PopulateCardMappings do
  use Ecto.Migration

  import Copi.CardMigration

  @backup_table :card_mappings_20270101173000_backup

  @mapping_files [
    "webapp-mappings-1.22.yaml",
    "webapp-mappings-2.0.yaml",
    "webapp-mappings-2.1.yaml",
    "webapp-mappings-2.2.yaml",
    "webapp-mappings-3.0.yaml",
    "mobileapp-mappings-2.0.yaml"
  ]

  def up do
    create table(@backup_table, primary_key: false) do
      add :card_id, references(:cards, on_delete: :delete_all), primary_key: true
      add :owasp_scp, {:array, :string}
      add :owasp_devguide, {:array, :string}
      add :owasp_asvs, {:array, :string}
      add :owasp_masvs, {:array, :string}
      add :owasp_mastg, {:array, :string}
      add :owasp_appsensor, {:array, :string}
      add :capec, {:array, :string}
      add :safecode, {:array, :string}
    end

    flush()

    paths = Enum.map(@mapping_files, &mapping_path/1)

    Enum.each(paths, &snapshot_original_mappings/1)
    Enum.each(paths, &map_cards/1)
  end

  def down do
    execute("""
    UPDATE cards AS c
    SET owasp_scp = b.owasp_scp,
        owasp_devguide = b.owasp_devguide,
        owasp_asvs = b.owasp_asvs,
        owasp_masvs = b.owasp_masvs,
        owasp_mastg = b.owasp_mastg,
        owasp_appsensor = b.owasp_appsensor,
        capec = b.capec,
        safecode = b.safecode
    FROM #{@backup_table} AS b
    WHERE c.id = b.card_id
    """)

    drop table(@backup_table)
  end

  defp mapping_path(filename) do
    Path.join(:code.priv_dir(:copi), "/repo/cornucopia/#{filename}")
  end

  defp snapshot_original_mappings(path) do
    %{"meta" => meta, "suits" => suits} = YamlElixir.read_from_file!(path)
    edition = String.trim(meta["edition"])
    version = meta["version"] |> to_string() |> String.trim()
    language = meta["language"] |> to_string() |> String.trim()

    external_ids =
      for suit <- suits,
          card <- suit["cards"],
          id = card["id"],
          is_binary(id) and String.trim(id) != "",
          uniq: true do
        String.trim(id)
      end

    if String.upcase(language) == "ALL" do
      repo().query!(
        """
        INSERT INTO #{@backup_table} (
          card_id, owasp_scp, owasp_devguide, owasp_asvs, owasp_masvs,
          owasp_mastg, owasp_appsensor, capec, safecode
        )
        SELECT
          id, owasp_scp, owasp_devguide, owasp_asvs, owasp_masvs,
          owasp_mastg, owasp_appsensor, capec, safecode
        FROM cards
        WHERE edition = $1 AND version = $2 AND external_id = ANY($3)
        ON CONFLICT (card_id) DO NOTHING
        """,
        [edition, version, external_ids]
      )
    else
      repo().query!(
        """
        INSERT INTO #{@backup_table} (
          card_id, owasp_scp, owasp_devguide, owasp_asvs, owasp_masvs,
          owasp_mastg, owasp_appsensor, capec, safecode
        )
        SELECT
          id, owasp_scp, owasp_devguide, owasp_asvs, owasp_masvs,
          owasp_mastg, owasp_appsensor, capec, safecode
        FROM cards
        WHERE edition = $1 AND version = $2 AND external_id = ANY($3) AND LOWER(language) = $4
        ON CONFLICT (card_id) DO NOTHING
        """,
        [edition, version, external_ids, String.downcase(language)]
      )
    end
  end
end
