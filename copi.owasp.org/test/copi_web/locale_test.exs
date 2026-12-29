defmodule CopiWeb.LocaleTest do
  # Changes application config, so it cannot run at the same time as other tests.
  use CopiWeb.ConnCase, async: false

  import Phoenix.LiveViewTest

  setup do
    previous = Application.get_env(:copi, :multilingual_enabled)
    on_exit(fn -> Application.put_env(:copi, :multilingual_enabled, previous) end)
    Application.put_env(:copi, :multilingual_enabled, true)
  end

  test "the site is in English until a language is chosen", %{conn: conn} do
    html = conn |> get("/cards") |> html_response(200)

    assert html =~ ~s(<html lang="en")
    assert menu(html) =~ "Cards"
    assert html =~ ~s(href="?locale=hi")
  end

  test "the chosen language is remembered on other pages", %{conn: conn} do
    conn = get(conn, "/cards?locale=hi")
    assert html_response(conn, 200) =~ ~s(<html lang="hi")

    html = conn |> get("/resources") |> html_response(200)
    assert html =~ ~s(<html lang="hi")
    assert menu(html) =~ hindi("Cards")

    conn = get(conn, "/resources?locale=en")
    assert conn |> get("/cards") |> html_response(200) |> menu() =~ "Cards"
  end

  test "a page stays in the chosen language after the LiveView connects", %{conn: conn} do
    {:ok, view, _html} = conn |> get("/cards?locale=hi") |> live("/games/new")

    assert has_element?(view, "nav a[href='/cards']", hindi("Cards"))
    assert has_element?(view, "nav a[lang='hi'][aria-current='true']")
    refute has_element?(view, "nav a[lang='en'][aria-current]")
  end

  test "content that is not translated yet is marked as English", %{conn: conn} do
    conn = get(conn, "/cards?locale=hi")

    html = html_response(conn, 200)
    assert html =~ ~s(<head lang="en">)
    assert html =~ ~s(<main lang="en">)

    home = conn |> get("/") |> html_response(200) |> LazyHTML.from_document()
    assert home |> LazyHTML.query("[lang='en'] main") |> Enum.count() == 1
    assert home |> LazyHTML.query("[lang='en'] footer") |> Enum.count() == 1
  end

  test "changing the language keeps the round that is shown", %{conn: conn} do
    {:ok, game} = Copi.Cornucopia.create_game(%{name: "Test game"})
    path = "/games/#{game.id}?round=1&locale=en"

    assert conn |> get(path) |> html_response(200) =~ ~s(href="?locale=hi&amp;round=1")
    {:ok, view, _html} = live(conn, path)
    assert has_element?(view, "nav a[lang='hi'][href='?locale=hi&round=1']")
  end

  test "unknown languages are ignored", %{conn: conn} do
    for query <- ["locale=xx", "locale=uk", "locale[]=hi", "locale[a]=hi", "locale="] do
      conn = get(conn, "/cards?" <> query)
      assert html_response(conn, 200) =~ ~s(<html lang="en")
      refute get_session(conn, "locale")
    end
  end

  test "text without a translation is shown in English" do
    Gettext.with_locale(CopiWeb.Gettext, "hi", fn ->
      assert Gettext.gettext(CopiWeb.Gettext, "Not translated yet") == "Not translated yet"
    end)
  end

  test "the menu is translated to every language in the picker" do
    for {locale, _name} <- CopiWeb.Locale.languages(), locale != "en" do
      missing = for text <- ~w(Home Play Cards Resources Privacy Sponsors Language), translate(locale, text) == text, do: text
      assert missing == [], "#{locale} is missing #{inspect(missing)}"
    end
  end

  describe "with MULTILINGUAL_ENABLED off" do
    test "there is no picker and the language cannot be changed", %{conn: conn} do
      Application.put_env(:copi, :multilingual_enabled, false)
      conn = get(conn, "/cards?locale=hi")
      html = html_response(conn, 200)

      assert html =~ ~s(<html lang="en")
      refute html =~ "?locale="
      refute get_session(conn, "locale")
    end

    test "a language chosen earlier is no longer used", %{conn: conn} do
      conn = get(conn, "/cards?locale=hi")
      Application.put_env(:copi, :multilingual_enabled, false)

      assert conn |> get("/cards") |> html_response(200) =~ ~s(<html lang="en")
      {:ok, view, _html} = live(conn, "/games/new")
      assert has_element?(view, "nav a[href='/cards']", "Cards")
    end
  end

  defp menu(html), do: html |> LazyHTML.from_document() |> LazyHTML.query("nav a[href='/cards']") |> LazyHTML.text()

  defp hindi(text), do: translate("hi", text)

  defp translate(locale, text) do
    Gettext.with_locale(CopiWeb.Gettext, locale, fn -> Gettext.gettext(CopiWeb.Gettext, text) end)
  end
end
