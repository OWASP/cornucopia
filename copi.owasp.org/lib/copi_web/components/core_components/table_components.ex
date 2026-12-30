defmodule CopiWeb.CoreComponents.TableComponents do
  use Phoenix.Component
  use Gettext, backend: CopiWeb.Gettext

  import CopiWeb.CoreComponents

  attr :player, :map
  attr :player_card, :map
  attr :is_current_player, :boolean, default: false
  attr :first_card_played, :map
  attr :highest_scoring_card, :map
  slot :inner_block, required: true

  def card_drop_zone(assigns) do
    ~H"""
    <div class="drop-zone border-2 border-zinc-100 rounded-lg flex justify-center items-center">
      <%= if @player_card == nil do %>
        <%= if @is_current_player do %>
          <div class="h-5/6 w-5/6 shadow-md bg-zinc-100 border-2 border-zinc-200 rounded-lg animate-pulse flex justify-center items-center">
          <%= if @first_card_played do %>
            <p class="play-instruction text-center text-zinc-600"><.play_suit_hint card={@first_card_played.card} /></p>
          <% else %>
            <p class="text-center text-zinc-600">{gettext("You can play any card")}</p>
          <% end %>
          </div>
        <% else %>
          <p class="text-center">{gettext("Waiting for %{name} to play their card", name: @player.name)}</p>
        <% end %>
        <% else %>
          <div
          class={[
          "",
          @player_card && @highest_scoring_card && @player_card.id == @highest_scoring_card.id && "ring-offset-2 ring-4 ring-amber-300"
        ]}
          >
            <%= render_slot(@inner_block) %>
          </div>
      <% end %>
    </div>
    """
  end

  attr :player_card, :map
  attr :game, :map
  def vote_card(assigns) do
    ~H"""
    <%= if @player_card != nil do %>
    <div class="my-2 flex flex-row justify-start items-center">
        <.icon name="hero-hand-thumb-up" class="h-8 w-8" />
        <p class="badge ml-4"><%= Enum.count(@player_card.votes) %> / <%= Enum.count(@game.players) %></p>
    </div>
    <% end %>
    """
  end

  # The site and the cards can be in different languages, so the suit needs its own lang.
  defp play_suit_hint(assigns) do
    [before_suit | after_suit] = String.split(gettext("You should play a %{suit} card", suit: "%{suit}"), "%{suit}", parts: 2)
    assigns = assign(assigns, before_suit: before_suit, after_suit: after_suit)

    ~H"{@before_suit}<em lang={@card.language}>{@card.category}</em>{@after_suit}"
  end
end
