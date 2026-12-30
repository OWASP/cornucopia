defmodule CopiWeb.CardHTML do
  use CopiWeb, :html
  use Phoenix.Component

  alias Copi.Cornucopia.Card

  embed_templates "card_html/*"

end
