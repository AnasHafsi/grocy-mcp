"""Tool definitions. Named tools cover everyday use; generic tools cover the rest of the API."""

from datetime import date, timedelta
from pathlib import Path
from base64 import b64encode
from typing import Any, Literal
from urllib.parse import quote

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError
from mcp.types import ToolAnnotations

from .client import GrocyClient, clean

READ = ToolAnnotations(read_only_hint=True, open_world_hint=False)
ADD = ToolAnnotations(read_only_hint=False, destructive_hint=False, open_world_hint=False)
CHANGE = ToolAnnotations(read_only_hint=False, destructive_hint=True, open_world_hint=False)

INSTRUCTIONS = """Grocy household management. Look up IDs before writing: find_products for products,
get_reference_data for locations, units, stores and lists. Never guess an ID.
Stock and recipe amounts are in the product's stock quantity unit. Dates are YYYY-MM-DD;
2999-12-31 means never expires. Use describe_api, api_get and api_write for anything without
a dedicated tool (chores, tasks, batteries, equipment, users, files, printing).
Confirm with the user before deleting or merging."""

REFERENCE = (
    "locations",
    "quantity_units",
    "product_groups",
    "shopping_locations",
    "shopping_lists",
    "meal_plan_sections",
)
UPLOAD_SUFFIXES = {".jpg", ".jpeg", ".png", ".gif", ".webp", ".pdf"}


def build_server(grocy: GrocyClient, local_files: bool = True) -> MCPServer:
    mcp = MCPServer("grocy", instructions=INSTRUCTIONS)

    async def names(entity: str) -> dict[int, str]:
        return {o["id"]: o["name"] for o in await grocy.objects(entity)}

    # -- products and stock -------------------------------------------------

    @mcp.tool(annotations=READ)
    async def find_products(search: str = "", limit: int = 50) -> list[dict]:
        """Find products by (partial) name. Includes products that are not in stock."""
        units, locations = await names("quantity_units"), await names("locations")
        needle = search.casefold()
        found = [p for p in await grocy.objects("products", order="name") if needle in p["name"].casefold()]
        return [
            {
                "product_id": p["id"],
                "name": p["name"],
                "stock_unit": units.get(p["qu_id_stock"]),
                "default_location": locations.get(p["location_id"]),
                "min_stock_amount": p["min_stock_amount"],
                "active": p["active"],
            }
            for p in found[:limit]
        ]

    @mcp.tool(annotations=READ)
    async def get_stock(search: str = "") -> list[dict]:
        """Current stock: amount and next due date per product, optionally filtered by name."""
        units = await names("quantity_units")
        needle = search.casefold()
        return [
            {
                "product_id": s["product_id"],
                "name": s["product"]["name"],
                "amount": s["amount"],
                "amount_opened": s["amount_opened"],
                "unit": units.get(s["product"]["qu_id_stock"]),
                "next_due_date": s["best_before_date"],
            }
            for s in await grocy.get("/stock")
            if needle in s["product"]["name"].casefold()
        ]

    @mcp.tool(annotations=READ)
    async def get_expiring(due_soon_days: int = 5) -> dict:
        """Products due soon, overdue, expired, or below their minimum stock amount."""
        data = await grocy.get("/stock/volatile", due_soon_days=due_soon_days)

        def brief(items: list[dict]) -> list[dict]:
            return [
                {
                    "product_id": i["product_id"],
                    "name": i["product"]["name"],
                    "amount": i["amount"],
                    "due_date": i["best_before_date"],
                }
                for i in items
            ]

        return {
            "due_soon": brief(data["due_products"]),
            "overdue": brief(data["overdue_products"]),
            "expired": brief(data["expired_products"]),
            "below_min_stock": data["missing_products"],
        }

    @mcp.tool(annotations=READ)
    async def get_product(product_id: int | None = None, barcode: str | None = None) -> dict:
        """Details of one product (by ID or barcode): totals, prices and individual stock entries."""
        if (product_id is None) == (barcode is None):
            raise ToolError("Give exactly one of product_id or barcode")
        if barcode is not None:
            details = await grocy.get(f"/stock/products/by-barcode/{quote(barcode, safe='')}")
            product_id = details["product"]["id"]
        else:
            details = await grocy.get(f"/stock/products/{product_id}")
        details["stock_entries"] = await grocy.get(f"/stock/products/{product_id}/entries")
        return details

    @mcp.tool(annotations=ADD)
    async def create_product(
        name: str,
        location_id: int,
        stock_unit_id: int,
        purchase_unit_id: int | None = None,
        product_group_id: int | None = None,
        min_stock_amount: float | None = None,
        default_best_before_days: int | None = None,
        description: str | None = None,
    ) -> dict:
        """Create a product. Check find_products first to avoid duplicates."""
        return await grocy.post(
            "/objects/products",
            {
                "name": name,
                "location_id": location_id,
                "qu_id_stock": stock_unit_id,
                "qu_id_purchase": purchase_unit_id or stock_unit_id,
                "product_group_id": product_group_id,
                "min_stock_amount": min_stock_amount,
                "default_best_before_days": default_best_before_days,
                "description": description,
            },
        )

    @mcp.tool(annotations=ADD)
    async def add_stock(
        product_id: int,
        amount: float,
        best_before_date: str | None = None,
        price: float | None = None,
        location_id: int | None = None,
        store_id: int | None = None,
        note: str | None = None,
    ) -> list[dict]:
        """Add a purchase to stock. price is per stock unit."""
        return await grocy.post(
            f"/stock/products/{product_id}/add",
            {
                "amount": amount,
                "best_before_date": best_before_date,
                "price": price,
                "location_id": location_id,
                "shopping_location_id": store_id,
                "note": note,
            },
        )

    @mcp.tool(annotations=CHANGE)
    async def consume_stock(
        product_id: int,
        amount: float,
        spoiled: bool = False,
        location_id: int | None = None,
        stock_entry_id: str | None = None,
    ) -> list[dict]:
        """Remove used or spoiled stock. Returns bookings; undo with undo_stock_transaction."""
        return await grocy.post(
            f"/stock/products/{product_id}/consume",
            {
                "amount": amount,
                "spoiled": spoiled,
                "location_id": location_id,
                "stock_entry_id": stock_entry_id,
            },
        )

    @mcp.tool(annotations=CHANGE)
    async def open_stock(product_id: int, amount: float = 1) -> list[dict]:
        """Mark stock as opened."""
        return await grocy.post(f"/stock/products/{product_id}/open", {"amount": amount})

    @mcp.tool(annotations=CHANGE)
    async def transfer_stock(
        product_id: int, amount: float, from_location_id: int, to_location_id: int
    ) -> list[dict]:
        """Move stock between locations."""
        return await grocy.post(
            f"/stock/products/{product_id}/transfer",
            {"amount": amount, "location_id_from": from_location_id, "location_id_to": to_location_id},
        )

    @mcp.tool(annotations=CHANGE)
    async def set_stock_amount(
        product_id: int, new_amount: float, best_before_date: str | None = None
    ) -> list[dict]:
        """Inventory correction: set the total amount in stock to new_amount."""
        return await grocy.post(
            f"/stock/products/{product_id}/inventory",
            {"new_amount": new_amount, "best_before_date": best_before_date},
        )

    @mcp.tool(annotations=CHANGE)
    async def undo_stock_transaction(transaction_id: str) -> dict:
        """Undo a stock change, using the transaction_id from its returned bookings."""
        return await grocy.post(f"/stock/transactions/{quote(transaction_id, safe='')}/undo")

    # -- shopping list ------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def get_shopping_list(list_id: int = 1) -> list[dict]:
        """Items on a shopping list."""
        products, units = await names("products"), await names("quantity_units")
        return [
            {
                "item_id": i["id"],
                "product_id": i["product_id"],
                "name": products.get(i["product_id"]),
                "amount_in_stock_unit": i["amount"],
                "display_unit": units.get(i["qu_id"]),
                "note": i["note"],
                "done": i["done"],
            }
            for i in await grocy.objects("shopping_list", f"shopping_list_id={list_id}")
        ]

    @mcp.tool(annotations=ADD)
    async def add_to_shopping_list(
        product_id: int, amount: float = 1, list_id: int = 1, note: str | None = None
    ) -> dict:
        """Add a product to a shopping list. Raises the amount if it is already listed."""
        if note is None:  # Grocy would otherwise clear the existing note
            existing = await grocy.objects(
                "shopping_list", f"product_id={product_id}", f"shopping_list_id={list_id}"
            )
            note = existing[0]["note"] if existing else None
        return await grocy.post(
            "/stock/shoppinglist/add-product",
            {"product_id": product_id, "product_amount": amount, "list_id": list_id, "note": note},
        )

    @mcp.tool(annotations=CHANGE)
    async def remove_from_shopping_list(item_id: int) -> dict:
        """Remove one item, using item_id from get_shopping_list."""
        return await grocy.request("DELETE", f"/objects/shopping_list/{item_id}")

    @mcp.tool(annotations=ADD)
    async def fill_shopping_list(
        source: Literal["below_min_stock", "overdue", "expired"], list_id: int = 1
    ) -> dict:
        """Add all products that are below minimum stock, overdue or expired."""
        kind = {"below_min_stock": "missing", "overdue": "overdue", "expired": "expired"}[source]
        return await grocy.post(f"/stock/shoppinglist/add-{kind}-products", {"list_id": list_id})

    @mcp.tool(annotations=CHANGE)
    async def clear_shopping_list(list_id: int = 1, done_only: bool = True) -> dict:
        """Clear ticked-off items, or the whole list with done_only=false."""
        return await grocy.post("/stock/shoppinglist/clear", {"list_id": list_id, "done_only": done_only})

    # -- recipes ------------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def list_recipes(search: str = "") -> list[dict]:
        """Recipes with whether current stock (and the shopping list) covers them."""
        fulfillment = {f["recipe_id"]: f for f in await grocy.get("/recipes/fulfillment")}
        needle = search.casefold()
        return [
            {
                "recipe_id": r["id"],
                "name": r["name"],
                "servings": r["desired_servings"],
                "in_stock": bool(fulfillment.get(r["id"], {}).get("need_fulfilled")),
                "covered_with_shopping_list": bool(
                    fulfillment.get(r["id"], {}).get("need_fulfilled_with_shopping_list")
                ),
                "missing_products": fulfillment.get(r["id"], {}).get("missing_products_count"),
            }
            # Grocy stores internal meal plan recipes in the same table
            for r in await grocy.objects("recipes", "type=normal", order="name")
            if needle in r["name"].casefold()
        ]

    @mcp.tool(annotations=READ)
    async def get_recipe(recipe_id: int) -> dict:
        """One recipe with instructions, ingredients and stock coverage."""
        recipe = await grocy.get(f"/objects/recipes/{recipe_id}")
        products, units = await names("products"), await names("quantity_units")
        recipe["ingredients"] = [
            {
                "ingredient_id": i["id"],
                "product_id": i["product_id"],
                "name": products.get(i["product_id"]),
                "amount_in_stock_unit": i["amount"],
                "display_unit": units.get(i["qu_id"]),
                "variable_amount": i["variable_amount"],
                "group": i["ingredient_group"],
                "note": i["note"],
            }
            for i in await grocy.objects("recipes_pos", f"recipe_id={recipe_id}")
        ]
        recipe["fulfillment"] = await grocy.get(f"/recipes/{recipe_id}/fulfillment")
        return recipe

    @mcp.tool(annotations=ADD)
    async def create_recipe(
        name: str,
        ingredients: list[dict],
        instructions_html: str | None = None,
        servings: int = 1,
    ) -> dict:
        """Create a recipe. Each ingredient: {product_id, amount (stock unit), note?, group?}."""
        rows = []
        for item in ingredients:  # validate everything before writing anything
            if "product_id" not in item or "amount" not in item:
                raise ToolError("Each ingredient needs product_id and amount")
            product = await grocy.get(f"/objects/products/{int(item['product_id'])}")
            rows.append(
                {
                    "product_id": product["id"],
                    "amount": item["amount"],
                    "qu_id": product["qu_id_stock"],
                    "note": item.get("note"),
                    "ingredient_group": item.get("group"),
                }
            )
        created = await grocy.post(
            "/objects/recipes",
            {
                "name": name,
                "description": instructions_html,
                "base_servings": servings,
                "desired_servings": servings,
            },
        )
        recipe_id = int(created["created_object_id"])
        for row in rows:
            await grocy.post("/objects/recipes_pos", {**row, "recipe_id": recipe_id})
        return {"recipe_id": recipe_id, "ingredients_added": len(rows)}

    @mcp.tool(annotations=CHANGE)
    async def consume_recipe(recipe_id: int) -> dict:
        """Remove a recipe's in-stock ingredients from stock (after cooking it)."""
        return await grocy.post(f"/recipes/{recipe_id}/consume")

    @mcp.tool(annotations=ADD)
    async def add_recipe_to_shopping_list(recipe_id: int) -> dict:
        """Add a recipe's missing ingredients to the shopping list."""
        return await grocy.post(f"/recipes/{recipe_id}/add-not-fulfilled-products-to-shoppinglist")

    # -- meal plan ----------------------------------------------------------

    @mcp.tool(annotations=READ)
    async def get_meal_plan(start: str | None = None, end: str | None = None) -> list[dict]:
        """Meal plan entries between two dates (default: today and the next 6 days)."""
        first = date.fromisoformat(start) if start else date.today()
        last = date.fromisoformat(end) if end else first + timedelta(days=6)
        recipes, products = await names("recipes"), await names("products")
        sections = await names("meal_plan_sections")
        entries = await grocy.objects("meal_plan", f"day>={first}", f"day<={last}", order="day")
        return [
            clean(
                {
                    "entry_id": e["id"],
                    "day": e["day"],
                    "section": sections.get(e["section_id"]) or None,
                    "type": e["type"],
                    "recipe_id": e["recipe_id"],
                    "recipe": recipes.get(e["recipe_id"]),
                    "servings": e["recipe_servings"] if e["type"] == "recipe" else None,
                    "product": products.get(e["product_id"]),
                    "product_amount": e["product_amount"] if e["type"] == "product" else None,
                    "note": e["note"],
                    "done": e["done"],
                }
            )
            for e in entries
        ]

    @mcp.tool(annotations=ADD)
    async def add_to_meal_plan(
        day: str,
        recipe_id: int | None = None,
        product_id: int | None = None,
        note: str | None = None,
        servings: float = 1,
        product_amount: float = 1,
        section_id: int | None = None,
    ) -> dict:
        """Plan a recipe, a product or a free-text note on a day. Give exactly one of the three."""
        if sum(x is not None for x in (recipe_id, product_id, note)) != 1:
            raise ToolError("Give exactly one of recipe_id, product_id or note")
        date.fromisoformat(day)
        body: dict[str, Any] = {"day": day, "section_id": section_id}
        if recipe_id is not None:
            body |= {"type": "recipe", "recipe_id": recipe_id, "recipe_servings": servings}
        elif product_id is not None:
            product = await grocy.get(f"/objects/products/{product_id}")
            body |= {
                "type": "product",
                "product_id": product_id,
                "product_amount": product_amount,
                "product_qu_id": product["qu_id_stock"],
            }
        else:
            body |= {"type": "note", "note": note}
        return await grocy.post("/objects/meal_plan", body)

    @mcp.tool(annotations=CHANGE)
    async def remove_from_meal_plan(entry_id: int) -> dict:
        """Delete a meal plan entry, using entry_id from get_meal_plan."""
        return await grocy.request("DELETE", f"/objects/meal_plan/{entry_id}")

    # -- everything else ----------------------------------------------------

    @mcp.tool(annotations=READ)
    async def get_reference_data() -> dict:
        """IDs and names of locations, units, product groups, stores, shopping lists and meal sections."""
        return {
            entity: [{"id": o["id"], "name": o["name"]} for o in await grocy.objects(entity)]
            for entity in REFERENCE
        }

    @mcp.tool(annotations=READ)
    async def list_objects(
        entity: str,
        filters: list[str] | None = None,
        order: str | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[dict]:
        """List any entity (chores, batteries, tasks, equipment, product_barcodes, stock_log, ...).
        filters look like 'name~milk' or 'id>5'; order like 'name:desc'."""
        return await grocy.objects(entity, *(filters or []), order=order, limit=limit, offset=offset)

    @mcp.tool(annotations=ADD)
    async def create_object(entity: str, fields: dict) -> dict:
        """Create a record of any entity."""
        return await grocy.request("POST", f"/objects/{quote(entity, safe='')}", json=fields)

    @mcp.tool(annotations=CHANGE)
    async def update_object(entity: str, object_id: int, fields: dict) -> dict:
        """Change some fields of a record of any entity."""
        return await grocy.request("PUT", f"/objects/{quote(entity, safe='')}/{object_id}", json=fields)

    @mcp.tool(annotations=CHANGE)
    async def delete_object(entity: str, object_id: int) -> dict:
        """Permanently delete a record. Cannot be undone; confirm with the user first."""
        return await grocy.request("DELETE", f"/objects/{quote(entity, safe='')}/{object_id}")

    @mcp.tool(annotations=READ)
    async def describe_api(search: str = "") -> list[dict]:
        """Search Grocy's API reference by path or summary, with parameters and body fields."""
        spec = await grocy.get("/openapi/specification")

        def resolve(node: dict) -> dict:
            while "$ref" in node:
                target = spec
                for key in node["$ref"][2:].split("/"):
                    target = target[key]
                node = target
            return node

        needle = search.casefold()
        found = []
        for path, operations in spec["paths"].items():
            for method, op in operations.items():
                if needle not in f"{path} {op.get('summary', '')}".casefold():
                    continue
                entry = {"method": method.upper(), "path": path, "summary": op.get("summary")}
                if needle:  # keep the unfiltered index short
                    entry["query"] = [resolve(p)["name"] for p in op.get("parameters", []) if resolve(p)["in"] == "query"]
                    for content in op.get("requestBody", {}).get("content", {}).values():
                        entry["body"] = resolve(content.get("schema", {})).get("properties")
                found.append(entry)
        return found

    @mcp.tool(annotations=READ)
    async def api_get(path: str, query: dict[str, str] | None = None) -> Any:
        """GET any API path below /api, e.g. /chores or /tasks."""
        return await grocy.request("GET", path, params=query)

    @mcp.tool(annotations=CHANGE)
    async def api_write(
        method: Literal["POST", "PUT", "DELETE"], path: str, body: dict | None = None
    ) -> Any:
        """Call any modifying API path below /api. Can delete data and manage users."""
        return await grocy.request(method, path, json=body)

    if local_files:
        @mcp.tool(annotations=CHANGE)
        async def upload_file(
            group: Literal["productpictures", "recipepictures", "equipmentmanuals", "userpictures", "userfiles"],
            file_path: str,
        ) -> dict:
            """Upload a local image or PDF. Then set e.g. the product's picture_file_name to file_name."""
            path = Path(file_path).expanduser()
            if path.suffix.lower() not in UPLOAD_SUFFIXES:
                raise ToolError(f"Only these file types can be uploaded: {sorted(UPLOAD_SUFFIXES)}")
            if not path.is_file():
                raise ToolError(f"No such file: {path}")
            encoded = b64encode(path.name.encode()).decode()
            await grocy.request("PUT", f"/files/{group}/{quote(encoded, safe='')}", content=path.read_bytes())
            return {"file_name": path.name}

    return mcp
