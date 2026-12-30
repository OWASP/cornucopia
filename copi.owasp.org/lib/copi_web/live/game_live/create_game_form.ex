defmodule CopiWeb.GameLive.CreateGameForm do
  use CopiWeb, :live_component

  alias Copi.Cornucopia
  alias Copi.Cornucopia.Game
  alias Copi.RateLimiter
  alias CopiWeb.GameLive.GameFormHelpers, as: GameFormHelpers

  @impl true
  def render(assigns) do
    ~H"""
    <div >
      <.header1 >
        <%= @title %>
        <:subtitle>{gettext("Use this form to manage game records in your database.")}</:subtitle>
      </.header1>

      <.simple_form
        for={@form}
        id="game-form"
        phx-target={@myself}
        phx-change="validate"
        phx-submit="save"
      >
        <.input field={@form[:name]} type="text" label={gettext "Give your game session a friendly name so people joining know what's up"} />

        <.input
          field={@form[:edition]}
          type="select"
          label={gettext "Choose the type of game you wish to play"}
          options={GameFormHelpers.edition_options()}
          >
        </.input>

        <%= if length(@language_options) > 1 do %>
          <.input field={@form[:language]} type="select" label={gettext("Choose the language of the cards")} options={@language_options} />
        <% end %>

        <input type="hidden" name="game[suits_edition]" value={@current_edition} />
        <input type="hidden" name="game[suits_language]" value={@current_language} />

        <.input field={@form[:suits]} label={gettext("Select the suits you want to play:")} multiple={true} type="checkbox" options={@suit_options} options_lang={@current_language} />

        <%= if @show_companion_suits do %>
          <.input
            id="game-companion-suits"
            field={%{@form[:suits] | errors: []}}
            label={gettext("Select the companion suits you want to play:")}
            multiple={true}
            type="checkbox"
            options={@companion_suit_options}
            options_lang="en"
          />
        <% end %>

        <:actions>
          <.primary_button type="submit" phx-disable-with={gettext("Starting game...")} class=""><%= gettext "Create the game" %></.primary_button>
        </:actions>
      </.simple_form>
    </div>
    """
  end

  @impl true
  def update(%{game: _} = assigns, socket) do
    catalog =
      GameFormHelpers.new_suit_catalog()
      |> GameFormHelpers.ensure_edition_in_catalog("webapp")

    changeset =
      Cornucopia.change_game(%Game{
        edition: "",
        name: "",
        suits: GameFormHelpers.default_suits_from_catalog(catalog, "webapp")
      })

    {:ok,
     socket
     |> assign(assigns)
     |> assign(:suit_catalog, catalog)
     |> assign_form(changeset)}
  end

  @impl true
  def handle_event("validate", %{"game" => game_params}, socket) do
    base_game = socket.assigns[:game] || %Game{}

    %{catalog: catalog, source_edition: source_edition, language: language, suits: suits} =
      prepare_submission(socket, game_params)

    changeset =
      case GameFormHelpers.resolve_edition(game_params["edition"]) do
        {:ok, edition} ->
          case GameFormHelpers.resolve_checkbox_suits_with_catalog(catalog, edition, source_edition, suits) do
            {:ok, checkbox_suits} ->
              base_game
              |> Cornucopia.change_game(%{
                edition: edition,
                language: language,
                name: game_params["name"],
                suits: checkbox_suits
              })

            {:error, :no_playable_suits} ->
              base_game
              |> Cornucopia.change_game(%{
                edition: edition,
                language: language,
                name: game_params["name"],
                suits: []
              })
              |> Ecto.Changeset.add_error(:suits, "Select at least one playable suit")
          end

        {:error, _reason} ->
          fallback_suits =
            case GameFormHelpers.resolve_checkbox_suits_with_catalog(catalog, "webapp", source_edition, suits) do
              {:ok, checkbox_suits} -> checkbox_suits
              {:error, :no_playable_suits} -> []
            end

          base_game
          |> Cornucopia.change_game(%{
            edition: "webapp",
            language: language,
            name: game_params["name"],
            suits: fallback_suits
          })
          |> Ecto.Changeset.add_error(:edition, "is invalid")
      end

    socket = assign(socket, :suit_catalog, catalog)
    {:noreply, assign_form_and_notify_parent(socket, Map.put(changeset, :action, :validate))}
  end

  def handle_event("save", %{"game" => game_params}, socket) do
    ip = socket.assigns[:client_ip] || {127, 0, 0, 1}

    case RateLimiter.check_rate(ip, :game_creation) do
      {:error, :rate_limit_exceeded} ->
        catalog = GameFormHelpers.ensure_edition_in_catalog(socket.assigns.suit_catalog, "webapp")

        reset_changeset =
          Cornucopia.change_game(%Game{
            edition: "",
            name: "",
            suits: GameFormHelpers.default_suits_from_catalog(catalog, "webapp")
          })

        send(
          self(),
          {:rate_limit_exceeded, reset_changeset, gettext("Too many game creation attempts. Please try again later.")}
        )

        {:noreply, assign_form(socket, reset_changeset)}

      {:ok, _remaining} ->
        save_after_rate_check(socket, game_params)
    end
  end

  defp save_after_rate_check(socket, game_params) do
    base_game = socket.assigns[:game] || %Game{}
    previous_edition = GameFormHelpers.current_form_edition(socket.assigns)

    case GameFormHelpers.resolve_edition(game_params["edition"]) do
      {:ok, edition} ->
        %{catalog: catalog, source_edition: source_edition, language: language, suits: suits} =
          prepare_submission(socket, game_params)

        socket = assign(socket, :suit_catalog, catalog)

        case GameFormHelpers.resolve_suits_for_save_with_catalog(catalog, edition, source_edition, suits) do
          {:ok, checkbox_suits, persisted_suits} ->
            case Cornucopia.create_game(%{
                   name: game_params["name"],
                   edition: edition,
                   language: language,
                   suits: persisted_suits
                 }) do
              {:ok, game} ->
                {:noreply,
                 socket
                 |> put_flash(:info, gettext("Game created successfully"))
                 |> push_navigate(to: ~p"/games/#{game.id}")}

              {:error, %Ecto.Changeset{} = changeset} ->
                redisplay_changeset = Ecto.Changeset.put_change(changeset, :suits, checkbox_suits)
                {:noreply, assign_form_and_notify_parent(socket, redisplay_changeset)}
            end

          {:error, :no_playable_suits} ->
            changeset =
              base_game
              |> Cornucopia.change_game(%{edition: edition, language: language, name: game_params["name"], suits: []})
              |> Ecto.Changeset.add_error(:suits, "Select at least one playable suit")
              |> Map.put(:action, :insert)

            {:noreply, assign_form_and_notify_parent(socket, changeset)}
        end

      {:error, _reason} ->
        language = if previous_edition == "webapp", do: socket.assigns.current_language, else: "en"
        catalog = GameFormHelpers.ensure_edition_in_catalog(socket.assigns.suit_catalog, "webapp", language)
        default_webapp_suits = GameFormHelpers.default_suits_from_catalog(catalog, "webapp")

        existing_suits =
          if previous_edition == "webapp",
            do: Ecto.Changeset.get_field(socket.assigns.form.source, :suits) || default_webapp_suits,
            else: default_webapp_suits

        changeset =
          base_game
          |> Cornucopia.change_game(%{
            edition: "webapp",
            language: language,
            name: game_params["name"],
            suits: existing_suits
          })
          |> Ecto.Changeset.add_error(:edition, "is invalid")
          |> Map.put(:action, :insert)

        {:noreply, assign_form_and_notify_parent(socket, changeset)}
    end
  end

  defp prepare_submission(socket, game_params) do
    GameFormHelpers.prepare_submission(
      socket.assigns.suit_catalog,
      game_params,
      GameFormHelpers.current_form_edition(socket.assigns),
      socket.assigns.current_language
    )
  end

  defp assign_form(socket, %Ecto.Changeset{} = changeset) do
    current_edition =
      changeset
      |> Ecto.Changeset.get_field(:edition)
      |> GameFormHelpers.normalize_edition()

    current_language = Ecto.Changeset.get_field(changeset, :language)
    catalog = GameFormHelpers.ensure_edition_in_catalog(socket.assigns.suit_catalog, current_edition, current_language)

    socket
    |> assign(:suit_catalog, catalog)
    |> assign(:current_edition, current_edition)
    |> assign(:current_language, current_language)
    |> assign(:language_options, GameFormHelpers.language_options(current_edition))
    |> assign(:suit_options, GameFormHelpers.deck_options_from_catalog(catalog, current_edition))
    |> assign(:companion_suit_options, GameFormHelpers.companion_options_from_catalog(catalog, current_edition))
    |> assign(:show_companion_suits, GameFormHelpers.companion_edition?(current_edition))
    |> assign(:form, to_form(changeset))
  end

  defp assign_form_and_notify_parent(socket, %Ecto.Changeset{} = changeset) do
    send(self(), {:update_parent, changeset})
    assign_form(socket, changeset)
  end
end
