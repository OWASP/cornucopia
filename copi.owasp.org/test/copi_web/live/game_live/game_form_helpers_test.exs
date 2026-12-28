defmodule CopiWeb.GameLive.GameFormHelpersTest do
  use Copi.DataCase, async: false
  alias CopiWeb.GameLive.GameFormHelpers

  describe "generate_suit_list_formatted_for_checkbox/1" do
    test "generates checkbox formatted suit list for webapp edition" do
      result = GameFormHelpers.generate_suit_list_formatted_for_checkbox("webapp")
      
      assert is_list(result)
      assert length(result) > 0
      # Check that all items are strings with edition prefix
      assert Enum.all?(result, fn suit -> String.starts_with?(suit, "webapp-") end)
    end

    test "generates checkbox formatted suit list for mobileapp edition" do
      result = GameFormHelpers.generate_suit_list_formatted_for_checkbox("mobileapp")
      
      assert is_list(result)
      assert Enum.all?(result, fn suit -> String.starts_with?(suit, "mobileapp-") end)
    end

    test "generates checkbox formatted suit list for eop edition" do
      result = GameFormHelpers.generate_suit_list_formatted_for_checkbox("eop")
      
      assert is_list(result)
      assert Enum.all?(result, fn suit -> String.starts_with?(suit, "eop-") end)
    end
  end

  describe "format_suits_before_saving_game/1" do
    test "removes edition prefix from suits" do
      suits = ["webapp-hearts", "webapp-diamonds", "webapp-clubs"]
      result = GameFormHelpers.format_suits_before_saving_game(suits)
      
      assert result == ["hearts", "diamonds", "clubs"]
    end

    test "filters out empty strings" do
      suits = ["webapp-hearts", "", "webapp-diamonds"]
      result = GameFormHelpers.format_suits_before_saving_game(suits)
      
      assert result == ["hearts", "diamonds"]
      refute "" in result
    end

    test "handles suits from different editions" do
      suits = ["eop-elevation", "mobileapp-data"]
      result = GameFormHelpers.format_suits_before_saving_game(suits)
      
      assert result == ["elevation", "data"]
    end

    test "handles empty list" do
      result = GameFormHelpers.format_suits_before_saving_game([])
      assert result == []
    end

    test "handles list with only empty strings" do
      result = GameFormHelpers.format_suits_before_saving_game(["", "", ""])
      assert result == []
    end
  end

  describe "format_list_of_suits_for_checkbox/1" do
    test "formats suits for webapp edition" do
      result = GameFormHelpers.format_list_of_suits_for_checkbox("webapp")
      
      assert is_list(result)
      # Check format is {key, label} tuples
      assert Enum.all?(result, fn 
        {key, label} when is_binary(key) and is_binary(label) -> true
        _ -> false
      end)
      
      # Check keys have edition prefix
      Enum.each(result, fn {key, _label} ->
        assert String.starts_with?(key, "webapp-")
      end)
    end

    test "formats suits for mobileapp edition" do
      result = GameFormHelpers.format_list_of_suits_for_checkbox("mobileapp")
      
      assert is_list(result)
      Enum.each(result, fn {key, _label} ->
        assert String.starts_with?(key, "mobileapp-")
      end)
    end

    test "capitalizes suit labels" do
      result = GameFormHelpers.format_list_of_suits_for_checkbox("webapp")
      
      # All labels should be capitalized
      Enum.each(result, fn {_key, label} ->
        assert label == String.capitalize(label)
      end)
    end
  end

  describe "resolve_checkbox_suits/3" do
    test "defaults omitted suits and switched-edition empty selections while rejecting explicit empty selection on same edition" do
      assert {:ok, result} = GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", nil)
      assert Enum.any?(result, fn suit -> String.starts_with?(suit, "webapp-") end)
      refute Enum.any?(result, fn suit -> String.starts_with?(suit, "companion-") end)

      assert GameFormHelpers.resolve_checkbox_suits("webapp", "mobileapp", [""]) == {:ok, result}
      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", [""]) == {:error, :no_playable_suits}
    end

    test "returns selected suits when they match the edition" do
      [first_suit, second_suit | _] = GameFormHelpers.generate_selected_suits_for_new_game("webapp")
      suits = ["", first_suit, second_suit]

      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", suits) ==
               {:ok, [first_suit, second_suit]}
    end

    test "generates new list when switching from previous edition's suits" do
      [first_mobile, second_mobile | _] = GameFormHelpers.generate_selected_suits_for_new_game("mobileapp")
      suits = ["", first_mobile, second_mobile]

      assert {:ok, result} = GameFormHelpers.resolve_checkbox_suits("webapp", "mobileapp", suits)
      assert Enum.any?(result, fn suit -> String.starts_with?(suit, "webapp-") end)
      refute Enum.any?(result, fn suit -> String.starts_with?(suit, "mobileapp-") end)
    end

    test "handles switching between eop and webapp editions" do
      [eop_suit | _] = GameFormHelpers.generate_selected_suits_for_new_game("eop")
      suits = ["", eop_suit]

      assert {:ok, result} = GameFormHelpers.resolve_checkbox_suits("webapp", "eop", suits)
      assert Enum.any?(result, fn suit -> String.starts_with?(suit, "webapp-") end)
      refute Enum.any?(result, fn suit -> String.starts_with?(suit, "eop-") end)
    end

    test "keeps companion suits when the selected edition still matches" do
      [webapp_suit | _] = GameFormHelpers.generate_selected_suits_for_new_game("webapp")
      [{companion_suit, _} | _] = GameFormHelpers.format_companion_suits_for_checkbox("webapp")

      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", ["", webapp_suit, companion_suit]) ==
               {:ok, [webapp_suit, companion_suit]}
    end

    test "keeps companion-only selections for host editions" do
      [{companion_suit, _} | _] = GameFormHelpers.format_companion_suits_for_checkbox("webapp")

      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", ["", companion_suit]) ==
               {:ok, [companion_suit]}
    end
  end

  describe "companion suit helpers" do
    test "does not include companion defaults for webapp and mobileapp" do
      webapp_suits = GameFormHelpers.generate_selected_suits_for_new_game("webapp")
      mobileapp_suits = GameFormHelpers.generate_selected_suits_for_new_game("mobileapp")

      refute Enum.any?(webapp_suits, fn suit -> String.starts_with?(suit, "companion-") end)
      refute Enum.any?(mobileapp_suits, fn suit -> String.starts_with?(suit, "companion-") end)
    end

    test "does not add companion defaults to other games" do
      result = GameFormHelpers.generate_selected_suits_for_new_game("eop")

      refute Enum.any?(result, fn suit -> String.starts_with?(suit, "companion-") end)
    end

    # Regression test for issue #2842 – single non-empty suit matching edition
    test "returns single suit when exactly one valid suit matches the edition" do
      [webapp_suit | _] = GameFormHelpers.generate_selected_suits_for_new_game("webapp")

      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", [webapp_suit]) ==
               {:ok, [webapp_suit]}
    end

    # Regression test for issue #2842 – single non-empty suit NOT matching edition
    test "replaces single previous-edition suit on edition switch and rejects foreign suit on same edition" do
      [mobile_suit | _] = GameFormHelpers.generate_selected_suits_for_new_game("mobileapp")

      assert {:ok, result} = GameFormHelpers.resolve_checkbox_suits("webapp", "mobileapp", [mobile_suit])
      assert Enum.any?(result, fn suit -> String.starts_with?(suit, "webapp-") end)
      refute Enum.any?(result, fn suit -> String.starts_with?(suit, "companion-") end)
      refute Enum.any?(result, fn suit -> String.starts_with?(suit, "mobileapp-") end)

      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", [mobile_suit]) ==
               {:error, :no_playable_suits}
    end
  end

  describe "get_suits_from_selected_deck/1" do
    test "returns webapp suits when no changes in form" do
      assigns = %{
        form: %{
          source: %{
            changes: nil
          }
        }
      }
      
      result = GameFormHelpers.get_suits_from_selected_deck(assigns)
      
      assert is_list(result)
      Enum.each(result, fn {key, _label} ->
        assert String.starts_with?(key, "webapp-")
      end)
    end

    test "returns webapp suits when empty changes in form" do
      assigns = %{
        form: %{
          source: %{
            changes: %{}
          }
        }
      }
      
      result = GameFormHelpers.get_suits_from_selected_deck(assigns)
      
      assert is_list(result)
      Enum.each(result, fn {key, _label} ->
        assert String.starts_with?(key, "webapp-")
      end)
    end

    test "returns edition-specific suits when edition in changes" do
      assigns = %{
        form: %{
          source: %{
            changes: %{edition: "mobileapp"}
          }
        }
      }
      
      result = GameFormHelpers.get_suits_from_selected_deck(assigns)
      
      assert is_list(result)
      Enum.each(result, fn {key, _label} ->
        assert String.starts_with?(key, "mobileapp-")
      end)
    end

    test "handles eop edition in changes" do
      assigns = %{
        form: %{
          source: %{
            changes: %{edition: "eop"}
          }
        }
      }
      
      result = GameFormHelpers.get_suits_from_selected_deck(assigns)
      
      Enum.each(result, fn {key, _label} ->
        assert String.starts_with?(key, "eop-")
      end)
    end
  end

  describe "companion helpers" do
    test "format_companion_suits_for_checkbox returns companion suits for supported edition" do
      result = GameFormHelpers.format_companion_suits_for_checkbox("webapp")

      assert is_list(result)
      assert Enum.all?(result, fn {key, _label} -> String.starts_with?(key, "companion-") end)
    end

    test "format_companion_suits_for_checkbox returns empty list for unsupported edition" do
      assert GameFormHelpers.format_companion_suits_for_checkbox("eop") == []
    end

    test "get_companion_suits_from_selected_deck returns companion suits for selected host edition" do
      assigns = %{form: %{source: %{changes: %{edition: "mobileapp"}}}}
      result = GameFormHelpers.get_companion_suits_from_selected_deck(assigns)

      assert is_list(result)
      assert Enum.all?(result, fn {key, _label} -> String.starts_with?(key, "companion-") end)
    end

    test "show_companion_suits? true only for host editions" do
      assert GameFormHelpers.show_companion_suits?(%{form: %{source: %{changes: %{edition: "webapp"}}}})
      assert GameFormHelpers.show_companion_suits?(%{form: %{source: %{changes: %{edition: "mobileapp"}}}})
      refute GameFormHelpers.show_companion_suits?(%{form: %{source: %{changes: %{edition: "eop"}}}})
    end

    test "resolve_checkbox_suits keeps companion-only suits for host editions" do
      [{companion_suit, _} | _] = GameFormHelpers.format_companion_suits_for_checkbox("webapp")
      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", [companion_suit]) == {:ok, [companion_suit]}
    end

    test "resolve_checkbox_suits falls back to target defaults when switching from host companion-only suits to non-host edition" do
      [{companion_suit, _} | _] = GameFormHelpers.format_companion_suits_for_checkbox("webapp")
      assert {:ok, result} = GameFormHelpers.resolve_checkbox_suits("eop", "webapp", [companion_suit])

      assert is_list(result)
      assert Enum.any?(result, fn suit -> String.starts_with?(suit, "eop-") end)
    end

    test "resolve_checkbox_suits rejects unprefixed suit names" do
      assert GameFormHelpers.resolve_checkbox_suits("webapp", "webapp", ["authentication"]) ==
               {:error, :no_playable_suits}
    end

    test "handles nil suits, whitespace/malformed editions, and changes lacking edition key without crashing" do
      assert GameFormHelpers.format_suits_before_saving_game(nil) == []
      assert GameFormHelpers.format_suits_before_saving_game(["webapp-"]) == []

      assert GameFormHelpers.resolve_edition(nil) == {:ok, "webapp"}
      assert GameFormHelpers.resolve_edition("") == {:ok, "webapp"}
      assert GameFormHelpers.resolve_edition("   ") == {:ok, "webapp"}
      assert GameFormHelpers.resolve_edition("  cumulus  ") == {:ok, "cumulus"}
      assert GameFormHelpers.resolve_edition("unsupported") == {:error, :unsupported_edition}
      assert GameFormHelpers.resolve_edition(123) == {:error, :invalid_edition}
      assert GameFormHelpers.normalize_edition("unsupported") == "webapp"

      default_saved_suits = GameFormHelpers.format_suits_before_saving_game(nil, nil)
      assert default_saved_suits != []
      refute Enum.any?(default_saved_suits, &String.starts_with?(&1, "webapp-"))
      assert GameFormHelpers.format_suits_before_saving_game("   ", nil) == default_saved_suits
      assert GameFormHelpers.format_suits_before_saving_game("webapp", ["webapp-NONEXISTENT"]) == []
      assert GameFormHelpers.resolve_suits_for_save("webapp", %{"bad" => "map"}) == {:error, :no_playable_suits}
      assert GameFormHelpers.resolve_suits_for_save("webapp", ["mobileapp-NONEXISTENT"]) == {:error, :no_playable_suits}
      assert GameFormHelpers.resolve_suits_for_save("webapp", [""]) == {:error, :no_playable_suits}

      [first_webapp_suit | _] = GameFormHelpers.generate_selected_suits_for_new_game("webapp")

      assert GameFormHelpers.resolve_suits_for_save("webapp", ["", first_webapp_suit, "mobileapp-NONEXISTENT"]) ==
               {:ok, [first_webapp_suit], GameFormHelpers.format_suits_before_saving_game([first_webapp_suit])}

      assert {:ok, eop_defaults} = GameFormHelpers.resolve_checkbox_suits("eop", "webapp", ["", first_webapp_suit])
      assert Enum.all?(eop_defaults, &String.starts_with?(&1, "eop-"))

      [{companion_suit, companion_label}] =
        GameFormHelpers.format_companion_suits_for_checkbox("webapp") |> Enum.take(1)

      assert GameFormHelpers.resolve_checkbox_suits("mobileapp", "webapp", ["", companion_suit]) ==
               {:ok, [companion_suit]}

      assert {:ok, mobile_plus_companion} =
               GameFormHelpers.resolve_checkbox_suits("mobileapp", "webapp", ["", first_webapp_suit, companion_suit])

      assert companion_suit in mobile_plus_companion
      assert Enum.any?(mobile_plus_companion, &String.starts_with?(&1, "mobileapp-"))

      assert {:ok, _checkbox_suits, persisted_mobile_plus_companion} =
               GameFormHelpers.resolve_suits_for_save("mobileapp", "webapp", ["", first_webapp_suit, companion_suit])

      assert companion_label in persisted_mobile_plus_companion

      assert GameFormHelpers.resolve_source_edition("  mobileapp  ", "webapp") == "mobileapp"
      assert GameFormHelpers.resolve_source_edition("unsupported", "cumulus") == "cumulus"
      assert GameFormHelpers.resolve_source_edition(nil, "cumulus") == "cumulus"

      assert {:ok, fallback_suits} = GameFormHelpers.resolve_checkbox_suits(nil, nil, nil)
      assert fallback_suits != []
      assert Enum.all?(fallback_suits, &String.starts_with?(&1, "webapp-"))

      assert GameFormHelpers.resolve_checkbox_suits("", "", nil) == {:ok, fallback_suits}
      assert GameFormHelpers.resolve_checkbox_suits("   ", "   ", nil) == {:ok, fallback_suits}

      assigns = %{form: %{source: %{changes: %{name: "Only Name Changed"}}}}
      result = GameFormHelpers.get_suits_from_selected_deck(assigns)
      assert Enum.all?(result, fn {key, _label} -> String.starts_with?(key, "webapp-") end)
    end
  end
end
