defmodule CopiWeb.CardControllerTest do
  use CopiWeb.ConnCase, async: false
  alias Copi.Repo

  alias Copi.Cornucopia

  @create_attrs %{capec: [], category: "some category", description: "some description", edition: "eop", external_id: "TEST2", language: "en", misc: "some misc", owasp_appsensor: [], owasp_asvs: [], owasp_masvs: [], biml: "", url: "", owasp_mastg: [] ,owasp_scp: [], owasp_devguide: [], safecode: [], value: "2", version: "1.0"}

  setup do
    previous = Application.get_env(:copi, :multilingual_enabled)

    on_exit(fn ->
      Application.put_env(:copi, :multilingual_enabled, previous)
      Gettext.put_locale(CopiWeb.Gettext, "en")
    end)

    :ok
  end

  def fixture(:card) do
    Repo.delete_all(Cornucopia.Card)
    {:ok, card} = Cornucopia.create_card(@create_attrs)
    card
  end

  defp create_card(_) do
    card = fixture(:card)
    %{card: card}
  end

  describe "index" do
    setup [:create_card]
    test "lists all cards", %{conn: conn, card: card} do
      conn = get(conn, "/cards")

      response = html_response(conn, 200)
      assert response =~ card.description
    end
  end

  describe "show" do
    setup [:create_card]

    test "shows chosen card", %{conn: conn, card: card} do
      conn = get(conn, "/cards/#{card.version}/#{card.external_id}")
      response = html_response(conn, 200)
      assert response =~ card.description
    end

    test "renders 404 when card not found", %{conn: conn} do
      assert_error_sent 404, fn ->
        get(conn, "/cards/1.0/NONEXISTENT")
      end
    end
  end

  describe "multilingual locale support" do
    setup do
      Repo.delete_all(Cornucopia.Card)

      {:ok, webapp_en} =
        Cornucopia.create_card(
          Map.merge(@create_attrs, %{
            edition: "webapp",
            suit_id: "VE",
            category: "DATA VALIDATION & ENCODING",
            external_id: "VE2",
            version: "3.0",
            language: "en",
            description: "English VE2 description"
          })
        )

      {:ok, webapp_hi} =
        Cornucopia.create_card(
          Map.merge(@create_attrs, %{
            edition: "webapp",
            suit_id: "VE",
            category: "डेटा सत्यापन एवं एन्कोडिंग",
            external_id: "VE2",
            version: "3.0",
            language: "hi",
            description: "हिन्दी VE2 विवरण"
          })
        )

      {:ok, eop_en} =
        Cornucopia.create_card(
          Map.merge(@create_attrs, %{
            edition: "eop",
            suit_id: "SP",
            category: "Spoofing",
            external_id: "SP2",
            version: "5.2",
            language: "en",
            description: "English EoP SP2 description"
          })
        )

      %{webapp_en: webapp_en, webapp_hi: webapp_hi, eop_en: eop_en}
    end

    test "shows translated cards and falls back to English for untranslated decks when MULTILINGUAL_ENABLED is true", %{
      conn: conn,
      webapp_en: webapp_en,
      webapp_hi: webapp_hi,
      eop_en: eop_en
    } do
      Application.put_env(:copi, :multilingual_enabled, true)

      conn = get(conn, "/cards?locale=hi")
      index_html = html_response(conn, 200)
      assert index_html =~ webapp_hi.description
      refute index_html =~ webapp_en.description
      assert index_html =~ eop_en.description

      # Remembers session locale on /cards/:version/:id and falls back to English when untranslated
      translated_html = conn |> get("/cards/3.0/VE2") |> html_response(200)
      assert translated_html =~ webapp_hi.description
      refute translated_html =~ webapp_en.description

      fallback_html = conn |> get("/cards/5.2/SP2") |> html_response(200)
      assert fallback_html =~ eop_en.description

      assert_error_sent 404, fn ->
        get(conn, "/cards/3.0/NONEXISTENT")
      end
    end

    test "keeps showing English cards when MULTILINGUAL_ENABLED is false", %{
      conn: conn,
      webapp_en: webapp_en,
      webapp_hi: webapp_hi
    } do
      Application.put_env(:copi, :multilingual_enabled, false)

      index_html = conn |> get("/cards?locale=hi") |> html_response(200)
      assert index_html =~ webapp_en.description
      refute index_html =~ webapp_hi.description

      show_html = conn |> get("/cards/3.0/VE2?locale=hi") |> html_response(200)
      assert show_html =~ webapp_en.description
      refute show_html =~ webapp_hi.description
    end
  end

  describe "format_capec/1" do
    test "returns refs unchanged" do
      refs = ["1234", "5678"]
      assert CopiWeb.CardController.format_capec(refs) == refs
    end

    test "returns empty list unchanged" do
      assert CopiWeb.CardController.format_capec([]) == []
    end
  end

end
