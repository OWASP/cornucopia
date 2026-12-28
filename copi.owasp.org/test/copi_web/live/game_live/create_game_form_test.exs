defmodule CopiWeb.GameLive.CreateGameFormTest do
  use CopiWeb.ConnCase, async: false
  import Phoenix.LiveViewTest
  alias Copi.RateLimiter

  setup %{conn: conn} do
    test_ip = {127, 0, 0, 1}
    RateLimiter.clear_ip(test_ip)
    # Set up IP address for rate limiting tests
    conn = Plug.Conn.put_private(conn, :connect_info, %{peer_data: %{address: test_ip}})
    {:ok, conn: conn, ip: test_ip}
  end

  defp component_view(view) do
    form_html = view |> element("#game-form") |> render()
    [_, cid] = Regex.run(~r/phx-target="(\d+)"/, form_html)
    with_target(view, String.to_integer(cid))
  end

  describe "rate limiting in game creation" do
    test "allows game creation under limit", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")
      
      result = view
        |> form("#game-form", game: %{name: "Test Game", edition: "webapp"})
        |> render_submit()

      # Should redirect on success
      assert {:ok, _view, _html} = follow_redirect(result, conn)
    end

    test "shows error message when limit exceeded", %{conn: conn, ip: _ip} do
      config = RateLimiter.get_config()
      limit = config.limits.game_creation

      # Create games up to the limit
      for i <- 1..limit do
        {:ok, view, _html} = live(conn, "/games/new")
        view
          |> form("#game-form", game: %{name: "Game #{i}", edition: "webapp"})
          |> render_submit()
      end

      # Next attempt should be blocked before edition validation runs
      {:ok, view, _html} = live(conn, "/games/new")
      blocked_html =
        view
        |> component_view()
        |> render_submit("save", %{"game" => %{"name" => "Blocked", "edition" => "unsupported"}})

      refute blocked_html =~ "is invalid"
      assert render(view) =~ "Too many game creation attempts. Please try again later."
      # Verify rate limit is exceeded (form stays, no redirect)
      assert has_element?(view, "#game-form")
      # Verify the rate limiter actually blocked the request
      assert {:error, :rate_limit_exceeded} = RateLimiter.check_rate({127, 0, 0, 1}, :game_creation)
    end

    test "validation errors don't consume rate limit", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      # Submit invalid form (empty name triggers validation)
      html = view
        |> form("#game-form", game: %{name: "", edition: "webapp"})
        |> render_change()

      assert html =~ "can" || html =~ "blank" || html =~ "required" || html =~ "invalid"

      # Should still be able to create a valid game (rate limit not consumed)
      result = view
        |> form("#game-form", game: %{name: "Valid Game", edition: "webapp"})
        |> render_submit()

      # Successful creation redirects
      assert {:ok, _view, _html} = follow_redirect(result, conn)
    end

    test "submit with invalid name hits changeset error path in save_game", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      # Submit with empty name − passes HTML form but fails server-side validate_required
      view
        |> form("#game-form", game: %{name: "", edition: "webapp"})
        |> render_submit()

      # Form should still be present (no redirect on error)
      assert has_element?(view, "#game-form")
    end

    test "validate updates form when edition changes", %{conn: conn} do
      {:ok, view, initial_html} = live(conn, "/games/new")

      assert initial_html =~ "How to play Cornucopia"
      assert initial_html =~ "Identify an application or application process to review"

      html =
        view
        |> form("#game-form", game: %{name: "A", edition: "mobileapp", suits: [""]})
        |> render_change()

      assert is_binary(html)
      assert html =~ "Create the game"
    end

    test "validate handles omitted, blank, and whitespace edition directly without form autofill", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      assert has_element?(view, "#howtoplay", "How to play Cornucopia")
      assert has_element?(view, "li", "except from the trump suit - Cornucopia")
      refute has_element?(view, "li", "Before starting the game the players agree on a starting suit")

      view
      |> component_view()
      |> render_change("validate", %{"game" => %{"name" => "Name Without Edition"}})

      assert has_element?(view, "#howtoplay", "How to play Cornucopia")
      assert has_element?(view, "li", "except from the trump suit - Cornucopia")
      assert render(view) =~ ~s(checked)
      assert has_element?(view, "#game-form")

      view
      |> component_view()
      |> render_change("validate", %{"game" => %{"name" => "Name Blank Edition", "edition" => "   "}})

      assert has_element?(view, "#howtoplay", "How to play Cornucopia")
      assert render(view) =~ ~s(checked)

      view
      |> component_view()
      |> render_change("validate", %{"game" => %{"name" => "Cumulus Session", "edition" => "  cumulus  "}})

      assert has_element?(view, "#howtoplay", "How to play OWASP Cumulus")
      assert has_element?(view, "li", "Before starting the game the players agree on a starting suit")
      refute has_element?(view, "li", "except from the trump suit - Cornucopia")
    end

    test "save defaults omitted or whitespace edition and omitted suits to Web defaults", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      result =
        view
        |> component_view()
        |> render_submit("save", %{"game" => %{"name" => "Defaulted Suits Game"}})

      assert {:error, {:live_redirect, %{to: "/games/" <> game_id}}} = result
      {:ok, saved_game} = Copi.Cornucopia.Game.find(game_id)
      assert saved_game.edition == "webapp"
      assert saved_game.suits != []

      {:ok, whitespace_view, _html} = live(conn, "/games/new")

      whitespace_result =
        whitespace_view
        |> component_view()
        |> render_submit("save", %{"game" => %{"name" => "Whitespace Edition Game", "edition" => "   "}})

      assert {:error, {:live_redirect, %{to: "/games/" <> ws_game_id}}} = whitespace_result
      {:ok, ws_game} = Copi.Cornucopia.Game.find(ws_game_id)
      assert ws_game.edition == "webapp"
      assert ws_game.suits != []
    end

    test "rejects unsupported and non-string editions and malformed or unplayable suits on validate and save", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      unsupported_validate =
        view
        |> component_view()
        |> render_change("validate", %{
          "game" => %{"name" => "Bad Deck", "edition" => "unsupported", "suits" => ["mobileapp-NONEXISTENT"]}
        })

      assert unsupported_validate =~ "is invalid"

      unplayable_suits_validate =
        view
        |> component_view()
        |> render_change("validate", %{
          "game" => %{"name" => "Unplayable Suits", "edition" => "webapp", "suits" => ["mobileapp-NONEXISTENT"]}
        })

      assert length(Regex.scan(~r/Select at least one playable suit/, unplayable_suits_validate)) == 1

      unsupported_save =
        view
        |> component_view()
        |> render_submit("save", %{"game" => %{"name" => "Bad Deck", "edition" => "unsupported"}})

      assert is_binary(unsupported_save)
      assert unsupported_save =~ "is invalid"
      assert has_element?(view, "#game-form")

      [valid_suit | _] = CopiWeb.GameLive.GameFormHelpers.generate_selected_suits_for_new_game("webapp")

      non_string_validate =
        view
        |> component_view()
        |> render_change("validate", %{
          "game" => %{"name" => "Malformed Edition", "edition" => %{"bad" => "value"}, "suits" => [valid_suit]}
        })

      assert non_string_validate =~ "is invalid"

      non_string_save =
        view
        |> component_view()
        |> render_submit("save", %{
          "game" => %{"name" => "Malformed Edition", "edition" => ["bad_list"], "suits" => [valid_suit]}
        })

      assert is_binary(non_string_save)
      assert non_string_save =~ "is invalid"
      assert has_element?(view, "#game-form")

      malformed_suits_save =
        view
        |> component_view()
        |> render_submit("save", %{
          "game" => %{"name" => "Malformed Suits", "edition" => "webapp", "suits" => %{"bad" => "map"}}
        })

      assert is_binary(malformed_suits_save)
      assert malformed_suits_save =~ "Select at least one playable suit"

      unplayable_suits_save =
        view
        |> component_view()
        |> render_submit("save", %{
          "game" => %{"name" => "Unplayable Suits", "edition" => "webapp", "suits" => ["mobileapp-NONEXISTENT"]}
        })

      assert is_binary(unplayable_suits_save)
      assert length(Regex.scan(~r/Select at least one playable suit/, unplayable_suits_save)) == 1
      assert has_element?(view, "#game-form")

      # Retrying save without checking any box submits only empty hidden suit inputs and still requires a suit
      retry_save =
        view
        |> form("#game-form", game: %{name: "Unplayable Suits"})
        |> render_submit()

      assert is_binary(retry_save)
      assert length(Regex.scan(~r/Select at least one playable suit/, retry_save)) == 1
      assert has_element?(view, "#game-form")

      mixed_result =
        view
        |> component_view()
        |> render_submit("save", %{
          "game" => %{
            "name" => "Mixed Suits Game",
            "edition" => "webapp",
            "suits" => ["", valid_suit, "mobileapp-NONEXISTENT"]
          }
        })

      assert {:error, {:live_redirect, %{to: "/games/" <> mixed_id}}} = mixed_result
      {:ok, mixed_game} = Copi.Cornucopia.Game.find(mixed_id)
      assert mixed_game.suits == CopiWeb.GameLive.GameFormHelpers.format_suits_before_saving_game([valid_suit])
    end

    test "preserves selected suit subset across validate and failed save and syncs parent rules on save errors", %{conn: conn} do
      {:ok, view, _html} = live(conn, "/games/new")

      [first_suit, second_suit | _] =
        CopiWeb.GameLive.GameFormHelpers.generate_selected_suits_for_new_game("webapp")

      [{companion_suit, _label} | _] =
        CopiWeb.GameLive.GameFormHelpers.format_companion_suits_for_checkbox("webapp")

      # Validation with mixed valid + stale suit on the same edition keeps only the valid choices checked
      view
      |> component_view()
      |> render_change("validate", %{
        "game" => %{
          "name" => "Subset Test",
          "edition" => "webapp",
          "suits" => ["", first_suit, companion_suit, "mobileapp-NONEXISTENT"]
        }
      })

      assert has_element?(view, ~s(input[type="checkbox"][value="#{first_suit}"][checked]))
      assert has_element?(view, ~s(input[type="checkbox"][value="#{companion_suit}"][checked]))
      refute has_element?(view, ~s(input[type="checkbox"][value="#{second_suit}"][checked]))

      # Failed save (blank name) keeps the user's selected checkbox keys checked for redisplay
      view
      |> component_view()
      |> render_submit("save", %{
        "game" => %{
          "name" => "",
          "edition" => "webapp",
          "suits" => ["", first_suit, companion_suit]
        }
      })

      assert has_element?(view, ~s(input[type="checkbox"][value="#{first_suit}"][checked]))
      assert has_element?(view, ~s(input[type="checkbox"][value="#{companion_suit}"][checked]))
      refute has_element?(view, ~s(input[type="checkbox"][value="#{second_suit}"][checked]))

      # Failed save after selecting Cumulus with an invalid edition resets parent rules back to Cornucopia
      view
      |> component_view()
      |> render_change("validate", %{"game" => %{"name" => "Cumulus", "edition" => "cumulus"}})

      assert has_element?(view, "#howtoplay", "How to play OWASP Cumulus")

      view
      |> component_view()
      |> render_submit("save", %{"game" => %{"name" => "Bad Save", "edition" => "unsupported"}})

      assert has_element?(view, "#howtoplay", "How to play Cornucopia")

      # Companion-only selection is preserved when switching between Web and Mobile
      view
      |> component_view()
      |> render_change("validate", %{
        "game" => %{
          "name" => "Companion Mobile",
          "edition" => "mobileapp",
          "suits_edition" => "webapp",
          "suits" => ["", companion_suit]
        }
      })

      assert has_element?(view, ~s(input[type="checkbox"][value="#{companion_suit}"][checked]))

      # Switching from Web to Mobile with both a Web suit and a companion suit keeps the companion suit checked alongside Mobile defaults
      [first_mobile_suit | _] =
        CopiWeb.GameLive.GameFormHelpers.generate_selected_suits_for_new_game("mobileapp")

      view
      |> component_view()
      |> render_change("validate", %{
        "game" => %{
          "name" => "Mixed Web To Mobile",
          "edition" => "mobileapp",
          "suits_edition" => "webapp",
          "suits" => ["", first_suit, companion_suit]
        }
      })

      assert has_element?(view, ~s(input[type="checkbox"][value="#{first_mobile_suit}"][checked]))
      assert has_element?(view, ~s(input[type="checkbox"][value="#{companion_suit}"][checked]))
      assert has_element?(view, ~s(input[type="hidden"][name="game[suits_edition]"][value="mobileapp"]))

      # Early submit before checkbox DOM redraw uses suits_edition hint to select new deck defaults
      view
      |> component_view()
      |> render_change("validate", %{"game" => %{"name" => "Early Submit", "edition" => "cumulus"}})

      assert has_element?(view, ~s(input[type="hidden"][name="game[suits_edition]"][value="cumulus"]))

      early_result =
        view
        |> component_view()
        |> render_submit("save", %{
          "game" => %{
            "name" => "Early Submit",
            "edition" => "cumulus",
            "suits_edition" => "mobileapp",
            "suits" => ["", first_mobile_suit]
          }
        })

      assert {:error, {:live_redirect, %{to: "/games/" <> early_id}}} = early_result
      {:ok, early_game} = Copi.Cornucopia.Game.find(early_id)

      expected_cumulus_suits =
        "cumulus"
        |> CopiWeb.GameLive.GameFormHelpers.generate_selected_suits_for_new_game()
        |> CopiWeb.GameLive.GameFormHelpers.format_suits_before_saving_game()

      assert early_game.edition == "cumulus"
      assert early_game.suits == expected_cumulus_suits
    end

    test "supports changing edition and creating a game on /games route", %{conn: conn} do
      {:ok, view, initial_html} = live(conn, "/games")

      assert initial_html =~ "How to play Cornucopia"
      assert has_element?(view, "li", "except from the trump suit - Cornucopia")
      refute has_element?(view, "li", "Before starting the game the players agree on a starting suit")

      view
      |> component_view()
      |> render_change("validate", %{"game" => %{"name" => "Index Route Game", "edition" => "cumulus"}})

      assert has_element?(view, "#howtoplay", "How to play OWASP Cumulus")
      assert has_element?(view, "li", "Before starting the game the players agree on a starting suit")
      refute has_element?(view, "li", "except from the trump suit - Cornucopia")

      result =
        view
        |> component_view()
        |> render_submit("save", %{"game" => %{"name" => "Index Route Game", "edition" => "cumulus"}})

      assert {:error, {:live_redirect, %{to: "/games/" <> game_id}}} = result
      {:ok, saved_game} = Copi.Cornucopia.Game.find(game_id)
      assert saved_game.edition == "cumulus"
      assert saved_game.suits != []
    end
  end
end
