defmodule CopiWeb.GameLive.ShowTest do
  use CopiWeb.ConnCase, async: false

  import Phoenix.LiveViewTest

  alias Copi.Cornucopia

  defmodule GameStub do
    def find(id) do
      case Application.get_env(:copi, :game_live_show_stub_mode, :real) do
        :real -> Copi.Cornucopia.Game.find(id)
        :not_found -> {:error, :not_found}
        :transient -> {:error, :temporary}
        {:sequence, list} ->
          case list do
            [head | tail] ->
              Application.put_env(:copi, :game_live_show_stub_mode, {:sequence, tail})
              resolve(head, id)

            [] ->
              Copi.Cornucopia.Game.find(id)
          end
      end
    end

    defp resolve(:real, id), do: Copi.Cornucopia.Game.find(id)
    defp resolve(:not_found, _id), do: {:error, :not_found}
    defp resolve(:transient, _id), do: {:error, :temporary}
  end

  defmodule RepoStub do
    def transaction(fun) do
      Copi.Repo.transaction(fun)
    end

    def insert(struct) do
      case Application.get_env(:copi, :game_live_show_repo_stub_mode, :real) do
        :fail_on_insert -> Copi.Repo.rollback(:simulated_insert_failure)
        _ -> Copi.Repo.insert(struct)
      end
    end

    def update_all(query, updates), do: Copi.Repo.update_all(query, updates)

    def rollback(reason), do: Copi.Repo.rollback(reason)
  end

  @game_attrs %{name: "Edge Case Test Game", edition: "webapp", suits: ["hearts", "clubs"]}

  defp create_game(_) do
    {:ok, game} = Cornucopia.create_game(@game_attrs)
    %{game: game}
  end

  describe "Show - Edge Cases" do
    setup [:create_game]

    setup do
      old_game_mod = Application.get_env(:copi, :game_live_show_game_module)
      old_mode = Application.get_env(:copi, :game_live_show_stub_mode)
      old_repo_mod = Application.get_env(:copi, :game_live_show_repo_module)
      old_repo_mode = Application.get_env(:copi, :game_live_show_repo_stub_mode)

      on_exit(fn ->
        Application.put_env(:copi, :game_live_show_game_module, old_game_mod)
        Application.put_env(:copi, :game_live_show_stub_mode, old_mode)
        Application.put_env(:copi, :game_live_show_repo_module, old_repo_mod)
        Application.put_env(:copi, :game_live_show_repo_stub_mode, old_repo_mode)
      end)

      :ok
    end

    test "prevents starting game with fewer than 3 players", %{conn: conn, game: game} do
      # Test with 0 players
      {:ok, view, html} = live(conn, "/games/#{game.id}")
      refute html =~ "Start Game"
      
      # Directly trigger start_game event to test server-side validation
      render_click(view, "start_game", %{})
      assert render(view) =~ "At least 3 players are required"
      
      {:ok, updated_game} = Cornucopia.Game.find(game.id)
      assert updated_game.started_at == nil

      # Test with 1 player
      {:ok, _player1} = Cornucopia.create_player(%{name: "Player 1", game_id: game.id})
      {:ok, view, html} = live(conn, "/games/#{game.id}")
      refute html =~ "Start Game"
      
      render_click(view, "start_game", %{})
      assert render(view) =~ "At least 3 players are required"

      # Test with 2 players
      {:ok, _player2} = Cornucopia.create_player(%{name: "Player 2", game_id: game.id})
      {:ok, view, html} = live(conn, "/games/#{game.id}")
      refute html =~ "Start Game"
      
      render_click(view, "start_game", %{})
      assert render(view) =~ "At least 3 players are required"
    end

    test "successfully starts game with 3+ players", %{conn: conn, game: game} do
      # Add 3 players
      {:ok, _player1} = Cornucopia.create_player(%{name: "Player 1", game_id: game.id})
      {:ok, _player2} = Cornucopia.create_player(%{name: "Player 2", game_id: game.id})
      {:ok, _player3} = Cornucopia.create_player(%{name: "Player 3", game_id: game.id})

      {:ok, view, html} = live(conn, "/games/#{game.id}")
      
      # Button should be visible with 3+ players
      assert html =~ "Start Game"

      # Start game
      view |> element("button", "Start Game") |> render_click()

      # Verify game was started
      {:ok, updated_game} = Cornucopia.Game.find(game.id)
      assert updated_game.started_at != nil
    end

    test "start_game deals cards when deck has cards", %{conn: conn, game: game} do
      {:ok, _player1} = Cornucopia.create_player(%{name: "Player 1", game_id: game.id})
      {:ok, _player2} = Cornucopia.create_player(%{name: "Player 2", game_id: game.id})
      {:ok, _player3} = Cornucopia.create_player(%{name: "Player 3", game_id: game.id})

      for i <- 1..3 do
        {:ok, _card} =
          Cornucopia.create_card(%{
            category: if(rem(i, 2) == 0, do: "clubs", else: "hearts"),
            value: "V#{i}",
            description: "D",
            edition: "webapp",
            version: "3.0",
            external_id: "GS#{i}",
            language: "en",
            misc: "m",
            owasp_scp: [],
            owasp_devguide: [],
            owasp_asvs: [],
            owasp_appsensor: [],
            capec: [],
            safecode: [],
            owasp_mastg: [],
            owasp_masvs: []
          })
      end

      {:ok, view, _html} = live(conn, "/games/#{game.id}")
      view |> element("button", "Start Game") |> render_click()

      {:ok, started_game} = Cornucopia.Game.find(game.id)
      dealt_count =
        started_game.players
        |> Enum.flat_map(& &1.dealt_cards)
        |> Enum.count()

      assert dealt_count > 0
    end

    test "does not restart an already started game", %{conn: conn, game: game} do
      # Add 3 players
      {:ok, _player1} = Cornucopia.create_player(%{name: "Player 1", game_id: game.id})
      {:ok, _player2} = Cornucopia.create_player(%{name: "Player 2", game_id: game.id})
      {:ok, _player3} = Cornucopia.create_player(%{name: "Player 3", game_id: game.id})

      # Start game first
      {:ok, started_game} = Cornucopia.update_game(game, %{started_at: DateTime.truncate(DateTime.utc_now(), :second)})
      original_time = started_game.started_at

      {:ok, view, html} = live(conn, "/games/#{started_game.id}")

      # Button should not be visible after game has started
      refute html =~ "Start Game"

      # Try to start again via direct event trigger - should do nothing
      render_click(view, "start_game", %{})

      # Verify started_at timestamp hasn't changed
      {:ok, updated_game} = Cornucopia.Game.find(started_game.id)
      assert DateTime.compare(updated_game.started_at, original_time) == :eq
    end

    test "start_game rolls back and shows an error when card dealing fails", %{conn: conn, game: game} do
      {:ok, _player1} = Cornucopia.create_player(%{name: "Player 1", game_id: game.id})
      {:ok, _player2} = Cornucopia.create_player(%{name: "Player 2", game_id: game.id})
      {:ok, _player3} = Cornucopia.create_player(%{name: "Player 3", game_id: game.id})

      {:ok, _card} =
        Cornucopia.create_card(%{
          category: "hearts",
          value: "V1",
          description: "D",
          edition: "webapp",
          version: "3.0",
          external_id: "RB1",
          language: "en",
          misc: "m",
          owasp_scp: [],
          owasp_devguide: [],
          owasp_asvs: [],
          owasp_appsensor: [],
          capec: [],
          safecode: [],
          owasp_mastg: [],
          owasp_masvs: []
        })

      {:ok, view, _html} = live(conn, "/games/#{game.id}")

      Application.put_env(:copi, :game_live_show_repo_module, RepoStub)
      Application.put_env(:copi, :game_live_show_repo_stub_mode, :fail_on_insert)

      render_click(view, "start_game", %{})

      assert render(view) =~ "Failed to start game due to a system error"

      {:ok, unchanged_game} = Cornucopia.Game.find(game.id)
      assert unchanged_game.started_at == nil

      dealt_count =
        unchanged_game.players
        |> Enum.flat_map(& &1.dealt_cards)
        |> Enum.count()

      assert dealt_count == 0
    end

    test "handle_info updates game when matching topic received", %{conn: conn, game: game} do
      {:ok, show_live, _html} = live(conn, "/games/#{game.id}")

      {:ok, updated_game} = Cornucopia.Game.find(game.id)

      send(show_live.pid, %{
        topic: "game:#{game.id}",
        event: "game:updated",
        payload: updated_game
      })

      :timer.sleep(50)
      assert render(show_live) =~ game.name
    end

    test "handle_info sets requested_round to rounds_played for finished game", %{conn: conn, game: game} do
      {:ok, finished_game} =
        Cornucopia.update_game(game, %{
          started_at: DateTime.truncate(DateTime.utc_now(), :second),
          finished_at: DateTime.truncate(DateTime.utc_now(), :second),
          rounds_played: 3
        })

      {:ok, finished_game_loaded} = Cornucopia.Game.find(finished_game.id)
      {:ok, show_live, _html} = live(conn, "/games/#{finished_game_loaded.id}")

      send(show_live.pid, %{
        topic: "game:#{finished_game_loaded.id}",
        event: "game:updated",
        payload: finished_game_loaded
      })

      :timer.sleep(50)
      refute render(show_live) =~ "Round 4:"
    end

    test "display_game_session/1 returns correct label for each edition", %{conn: _conn, game: _game} do
      alias CopiWeb.GameLive.Show
      assert Show.display_game_session("webapp")    == "Cornucopia Web Session:"
      assert Show.display_game_session("ecommerce") == "Cornucopia Web Session:"
      assert Show.display_game_session("mobileapp") == "Cornucopia Mobile Session:"
      assert Show.display_game_session("masvs")     == "Cornucopia Mobile Session:"
      assert Show.display_game_session("mlsec")     == "Elevation of MLSec Session:"
      assert Show.display_game_session("cumulus")   == "OWASP Cumulus Session:"
      assert Show.display_game_session("eop")       == "EoP Session:"
    end

    test "card_played_in_round/2 returns nil when no card matches", %{conn: _conn, game: _game} do
      alias CopiWeb.GameLive.Show
      assert Show.card_played_in_round([], 1) == nil
    end

    test "card_played_in_round/2 returns the matching card", %{conn: _conn, game: _game} do
      alias CopiWeb.GameLive.Show

      cards = [%{played_in_round: 1, id: "a"}, %{played_in_round: 2, id: "b"}]
      assert Show.card_played_in_round(cards, 2) == %{played_in_round: 2, id: "b"}
    end

    test "topic/1 builds topic strings", %{conn: _conn, game: _game} do
      alias CopiWeb.GameLive.Show
      assert Show.topic(1) == "game:1"
      assert Show.topic("xyz") == "game:xyz"
    end

    test "handle_info ignores update for a different game id", %{conn: conn, game: game} do
      {:ok, show_live, _html} = live(conn, "/games/#{game.id}")

      {:ok, other_game} = Copi.Cornucopia.create_game(%{name: "other"})
      {:ok, other_game_loaded} = Copi.Cornucopia.Game.find(other_game.id)

      send(show_live.pid, %{
        topic: "game:#{game.id}",
        event: "game:updated",
        payload: other_game_loaded
      })

      :timer.sleep(50)
      assert render(show_live) =~ game.name
    end

    test "handle_params uses rounds_played directly for finished game", %{conn: conn, game: game} do
      {:ok, finished_game} =
        Cornucopia.update_game(game, %{
          started_at: DateTime.truncate(DateTime.utc_now(), :second),
          finished_at: DateTime.truncate(DateTime.utc_now(), :second),
          rounds_played: 2
        })

      {:ok, _view, html} = live(conn, "/games/#{finished_game.id}")
      assert html =~ finished_game.name
    end

    test "shows every stored player for this game and no players from other games", %{conn: conn, game: game} do
      {:ok, first_player} = Cornucopia.create_player(%{name: "First Resume", game_id: game.id})
      {:ok, second_player} = Cornucopia.create_player(%{name: "Second Resume", game_id: game.id})
      {:ok, other_game} = Cornucopia.create_game(%{name: "Other Game"})
      {:ok, other_player} = Cornucopia.create_player(%{name: "Other Resume", game_id: other_game.id})

      conn =
        conn
        |> init_test_session(%{
          "resume_player_session" => [
            %{"game_id" => game.id, "player_id" => first_player.id},
            %{"game_id" => game.id, "player_id" => second_player.id},
            %{"game_id" => other_game.id, "player_id" => other_player.id}
          ]
        })

      {:ok, _view, html} = live(conn, "/games/#{game.id}")

      assert html =~ "Resume a player session from this browser."
      assert html =~ "Resume First Resume"
      assert html =~ "Resume Second Resume"
      assert html =~ "/games/#{game.id}/players/#{first_player.id}"
      assert html =~ "/games/#{game.id}/players/#{second_player.id}"
      refute html =~ "Resume Other Resume"
      refute html =~ "/games/#{other_game.id}/players/#{other_player.id}"
    end

    test "handle_info with non-matching topic is no-op", %{conn: conn, game: game} do
      {:ok, show_live, _html} = live(conn, "/games/#{game.id}")
      {:ok, updated_game} = Cornucopia.Game.find(game.id)

      send(show_live.pid, %{
        topic: "game:completely-different-id",
        event: "game:updated",
        payload: updated_game
      })

      :timer.sleep(50)
      assert render(show_live) =~ game.name
    end

    test "retry handle_info does not crash and keeps view active", %{conn: conn, game: game} do
      {:ok, show_live, _html} = live(conn, "/games/#{game.id}")

      send(show_live.pid, {:retry_game_load, %{"game_id" => game.id}})
      :timer.sleep(50)

      assert render(show_live) =~ game.name
    end

    test "redirects to /games when game does not exist", %{conn: conn} do
      assert {:error, {:redirect, %{to: "/games", flash: %{"error" => "Game not found."}}}} =
               live(conn, "/games/00000000000000000000000099")
    end

    test "redirects to /games on transient load when no previous game assign", %{conn: conn, game: game} do
      Application.put_env(:copi, :game_live_show_game_module, GameStub)
      Application.put_env(:copi, :game_live_show_stub_mode, :transient)

      assert {:error, {:redirect, %{to: "/games"}}} = live(conn, "/games/#{game.id}")
    end

    test "retry flow increments counter then stops retrying", %{conn: conn, game: game} do
      Application.put_env(:copi, :game_live_show_game_module, GameStub)
      Application.put_env(:copi, :game_live_show_stub_mode, :real)

      {:ok, show_live, _html} = live(conn, "/games/#{game.id}")

      Application.put_env(:copi, :game_live_show_stub_mode, :transient)

      send(show_live.pid, {:retry_game_load, %{"game_id" => game.id}})
      :timer.sleep(50)
      send(show_live.pid, {:retry_game_load, %{"game_id" => game.id}})
      :timer.sleep(50)
      send(show_live.pid, {:retry_game_load, %{"game_id" => game.id}})
      :timer.sleep(50)

      assert render(show_live) =~ "Temporary issue loading game"
    end

    test "invalid round value falls back to current round and stays on page", %{conn: conn, game: game} do
      {:ok, _view, html} = live(conn, "/games/#{game.id}?round=999")
      assert html =~ game.name
      assert html =~ "Invalid round value. Showing current round instead."
    end

    test "round=current resolves to current round without invalid round flash", %{conn: conn, game: game} do
      {:ok, started_game} =
        Cornucopia.update_game(game, %{
          started_at: DateTime.truncate(DateTime.utc_now(), :second),
          rounds_played: 1
        })

      {:ok, _view, html} = live(conn, "/games/#{started_game.id}?round=current")
      assert html =~ "Round <strong>2</strong>:"
      refute html =~ "Invalid round value. Showing current round instead."
    end

    test "finished game disables next-round arrow on final round and links to ?round=current from penultimate round", %{conn: conn, game: game} do
      {:ok, finished_game} =
        Cornucopia.update_game(game, %{
          started_at: DateTime.truncate(DateTime.utc_now(), :second),
          finished_at: DateTime.truncate(DateTime.utc_now(), :second),
          rounds_played: 2
        })

      {:ok, final_round_view, final_round_html} = live(conn, "/games/#{finished_game.id}")
      assert final_round_html =~ "Viewing round <strong>2</strong>:"
      assert has_element?(
               final_round_view,
               ".round-nav a.pointer-events-none span.hero-arrow-right-solid"
             )
      refute has_element?(final_round_view, ".round-nav a[href=\"?round=3\"]")
      refute final_round_html =~ "?round=current"

      {:ok, prev_round_view, prev_round_html} = live(conn, "/games/#{finished_game.id}?round=1")
      assert prev_round_html =~ "Viewing round <strong>1</strong>:"
      assert has_element?(
               prev_round_view,
               ".round-nav a[href=\"?round=current\"] span.hero-arrow-right-solid"
             )
      refute has_element?(
               prev_round_view,
               ".round-nav a.pointer-events-none span.hero-arrow-right-solid"
             )

      {:ok, _view, current_round_html} = live(conn, "/games/#{finished_game.id}?round=current")
      assert current_round_html =~ "Viewing round <strong>2</strong>:"
      refute current_round_html =~ "Invalid round value. Showing current round instead."
    end

    test "start_game does not deal duplicate cards when another request already started the game", %{conn: conn, game: game} do
      for name <- ["Alice", "Bob", "Carol"] do
        {:ok, _player} = Cornucopia.create_player(%{name: name, game_id: game.id})
      end

      {:ok, _card} =
        Cornucopia.create_card(%{
          category: "hearts",
          value: "V1",
          description: "D",
          edition: "webapp",
          version: "3.0",
          external_id: "ATOMIC1",
          language: "en",
          misc: "m",
          owasp_scp: [],
          owasp_devguide: [],
          owasp_asvs: [],
          owasp_appsensor: [],
          capec: [],
          safecode: [],
          owasp_mastg: [],
          owasp_masvs: []
        })

      assert Cornucopia.list_cards_shuffled(game.edition, game.suits, "3.0", game.language) != []

      {:ok, view1, _html} = live(conn, "/games/#{game.id}")
      {:ok, view2, _html} = live(conn, "/games/#{game.id}")

      {:ok, _started_game} =
        Cornucopia.update_game(game, %{
          started_at: DateTime.truncate(DateTime.utc_now(), :second)
        })

      render_click(view1, "start_game")
      html2 = render_click(view2, "start_game")

      refute html2 =~ "Failed to start game"
      refute html2 =~ "Start Game"
      assert Copi.Repo.aggregate(Copi.Cornucopia.DealtCard, :count, :id) == 0
    end

    test "start_game reloads players inside transaction so a late joiner receives cards", %{conn: conn, game: game} do
      for name <- ["Alice", "Bob", "Carol"] do
        {:ok, _player} = Cornucopia.create_player(%{name: name, game_id: game.id})
      end

      for i <- 1..4 do
        {:ok, _card} =
          Cornucopia.create_card(%{
            category: "hearts",
            value: "L#{i}",
            description: "D",
            edition: "webapp",
            version: "3.0",
            external_id: "LATE#{i}",
            language: "en",
            misc: "m",
            owasp_scp: [],
            owasp_devguide: [],
            owasp_asvs: [],
            owasp_appsensor: [],
            capec: [],
            safecode: [],
            owasp_mastg: [],
            owasp_masvs: []
          })
      end

      {:ok, view, _html} = live(conn, "/games/#{game.id}")

      # Join a 4th player after mount without broadcasting so the view has a stale player list.
      {:ok, dave} = Cornucopia.create_player(%{name: "Dave", game_id: game.id})

      render_click(view, "start_game")

      {:ok, started_game} = Cornucopia.Game.find(game.id)
      dave_after = Enum.find(started_game.players, &(&1.id == dave.id))
      assert length(dave_after.dealt_cards) == 1
    end

    test "start_game rolls back claim when player count drops below 3 after mount", %{conn: conn, game: game} do
      [alice | _] =
        for name <- ["Alice", "Bob", "Carol"] do
          {:ok, player} = Cornucopia.create_player(%{name: name, game_id: game.id})
          player
        end

      {:ok, view, _html} = live(conn, "/games/#{game.id}")

      {:ok, _deleted} = Copi.Repo.delete(alice)

      html = render_click(view, "start_game")

      assert html =~ "At least 3 players are required"
      refute has_element?(view, "button[phx-click='start_game']")
      {:ok, game_after} = Cornucopia.Game.find(game.id)
      assert is_nil(game_after.started_at)
      assert Copi.Repo.aggregate(Copi.Cornucopia.DealtCard, :count, :id) == 0
    end
  end
end

defmodule CopiWeb.GameLive.ShowConcurrentTest do
  use ExUnit.Case, async: false

  import Ecto.Query
  import Phoenix.ConnTest
  import Phoenix.LiveViewTest

  alias Copi.Cornucopia
  alias Copi.Cornucopia.{Card, DealtCard, Game, Player}
  alias Copi.Repo

  @endpoint CopiWeb.Endpoint

  defmodule SyncRepoStub do
    def transaction(fun), do: Repo.transaction(fun)

    def update_all(query, updates) do
      sync_pid = Application.get_env(:copi, :game_live_show_sync_pid)

      if is_pid(sync_pid) do
        send(sync_pid, {:claim_attempting, self()})
      end

      result = Repo.update_all(query, updates)

      if is_pid(sync_pid) do
        case result do
          {1, _} ->
            send(sync_pid, {:claim_won, self()})

            receive do
              :release_winner -> :ok
            after
              5_000 -> raise "timed out waiting to release winning claim"
            end

          _ ->
            send(sync_pid, {:claim_finished, self(), result})
        end
      end

      result
    end

    def insert(struct), do: Repo.insert(struct)
    def rollback(reason), do: Repo.rollback(reason)
  end

  setup do
    Ecto.Adapters.SQL.Sandbox.mode(Repo, :auto)
    old_repo_mod = Application.get_env(:copi, :game_live_show_repo_module)
    old_sync_pid = Application.get_env(:copi, :game_live_show_sync_pid)

    Application.put_env(:copi, :game_live_show_repo_module, SyncRepoStub)

    on_exit(fn ->
      Application.put_env(:copi, :game_live_show_repo_module, old_repo_mod)
      Application.put_env(:copi, :game_live_show_sync_pid, old_sync_pid)
      Ecto.Adapters.SQL.Sandbox.mode(Repo, :manual)
    end)

    :ok
  end

  test "concurrent start_game requests on an unstarted game deal each card exactly once" do
    unique_suffix = System.unique_integer([:positive])
    fixture_external_ids = for i <- 1..6, do: "CONC_#{unique_suffix}_#{i}"

    {:ok, game} =
      Cornucopia.create_game(%{name: "Concurrent Start Test", edition: "webapp", suits: ["hearts"]})

    # Register before creating players/cards so LIFO on_exit cleans up even on
    # partial setup failures while Sandbox mode is still :auto.
    on_exit(fn ->
      fixture_player_ids =
        Repo.all(from p in Player, where: p.game_id == ^game.id, select: p.id)

      Repo.delete_all(from dc in DealtCard, where: dc.player_id in ^fixture_player_ids)
      Repo.delete_all(from p in Player, where: p.game_id == ^game.id)
      Repo.delete_all(from g in Game, where: g.id == ^game.id)
      Repo.delete_all(from c in Card, where: c.external_id in ^fixture_external_ids)
    end)

    for name <- ["Alice", "Bob", "Carol"] do
      {:ok, _player} = Cornucopia.create_player(%{name: name, game_id: game.id})
    end

    for {external_id, i} <- Enum.with_index(fixture_external_ids, 1) do
      {:ok, _card} =
        Cornucopia.create_card(%{
          category: "hearts",
          value: "C#{i}",
          description: "D",
          edition: "webapp",
          version: "3.0",
          external_id: external_id,
          language: "en",
          misc: "m",
          owasp_scp: [],
          owasp_devguide: [],
          owasp_asvs: [],
          owasp_appsensor: [],
          capec: [],
          safecode: [],
          owasp_mastg: [],
          owasp_masvs: []
        })
    end

    expected_deck = Cornucopia.list_cards_shuffled(game.edition, game.suits, "3.0", game.language)
    assert length(expected_deck) == length(fixture_external_ids)

    {:ok, view1, _html} = live(build_conn(), "/games/#{game.id}")
    {:ok, view2, _html} = live(build_conn(), "/games/#{game.id}")

    Application.put_env(:copi, :game_live_show_sync_pid, self())

    task1 = Task.async(fn -> render_click(view1, "start_game") end)
    assert_receive {:claim_attempting, winner_pid}, 5_000
    assert_receive {:claim_won, ^winner_pid}, 5_000

    # Launch the second start_game while the winner still holds the games row lock.
    task2 = Task.async(fn -> render_click(view2, "start_game") end)
    assert_receive {:claim_attempting, loser_pid}, 5_000
    refute loser_pid == winner_pid

    # Confirm the competing UPDATE is actually blocked by the winner's transaction.
    refute_receive {:claim_finished, ^loser_pid, _}, 150

    send(winner_pid, :release_winner)

    assert_receive {:claim_finished, ^loser_pid, {0, _}}, 5_000

    [html1, html2] = Task.await_many([task1, task2], 10_000)

    refute html1 =~ "Failed to start game"
    refute html2 =~ "Failed to start game"
    refute html1 =~ "Start Game"
    refute html2 =~ "Start Game"

    dealt_cards =
      Repo.all(
        from dc in DealtCard,
          join: p in assoc(dc, :player),
          where: p.game_id == ^game.id
      )

    assert length(dealt_cards) == length(expected_deck)
    assert dealt_cards |> Enum.map(& &1.card_id) |> Enum.uniq() |> length() == length(expected_deck)
  end
end
