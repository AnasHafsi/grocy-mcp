"""End-to-end tests. They WRITE data: point GROCY_TEST_URL at a throwaway demo instance."""

import asyncio
import json
import os
from datetime import date

import pytest
from mcp.client.client import Client

from grocy_mcp.client import GrocyClient
from grocy_mcp.server import build_server

URL = os.environ.get("GROCY_TEST_URL")
pytestmark = pytest.mark.skipif(not URL, reason="GROCY_TEST_URL not set")


def run(scenario):
    async def main():
        async with Client(build_server(GrocyClient(URL))) as client:

            async def call(name, /, **args):
                result = await client.call_tool(name, args)
                text = result.content[0].text if result.content else ""
                assert not result.is_error, f"{name}: {text}"
                data = result.structured_content
                if data is None:
                    blocks = [json.loads(c.text) for c in result.content]
                    return blocks[0] if len(blocks) == 1 else blocks
                return data["result"] if set(data) == {"result"} else data

            await scenario(client, call)

    asyncio.run(main())


def test_stock_shopping_recipe_and_meal_plan():
    async def scenario(client, call):
        ref = await call("get_reference_data")
        stamp = os.urandom(4).hex()
        product = int(
            (
                await call(
                    "create_product",
                    name=f"Test {stamp}",
                    location_id=ref["locations"][0]["id"],
                    stock_unit_id=ref["quantity_units"][0]["id"],
                )
            )["created_object_id"]
        )
        assert [p["product_id"] for p in await call("find_products", search=stamp)] == [product]

        await call("add_stock", product_id=product, amount=5, best_before_date="2999-12-31")
        booking = await call("consume_stock", product_id=product, amount=2)
        assert (await call("get_stock", search=stamp))[0]["amount"] == 3
        await call("undo_stock_transaction", transaction_id=booking[0]["transaction_id"])
        assert (await call("get_stock", search=stamp))[0]["amount"] == 5
        await call("open_stock", product_id=product)
        await call("set_stock_amount", product_id=product, new_amount=1)
        assert (await call("get_product", product_id=product))["stock_amount"] == 1
        await call("get_expiring")

        await call("add_to_shopping_list", product_id=product, amount=2, note="keep me")
        await call("add_to_shopping_list", product_id=product, amount=1)
        (item,) = [i for i in await call("get_shopping_list") if i["product_id"] == product]
        assert (item["amount_in_stock_unit"], item["note"]) == (3, "keep me")
        await call("remove_from_shopping_list", item_id=item["item_id"])

        recipe = (
            await call("create_recipe", name=f"Dish {stamp}", ingredients=[{"product_id": product, "amount": 1}])
        )["recipe_id"]
        assert (await call("list_recipes", search=stamp))[0]["in_stock"]
        assert (await call("get_recipe", recipe_id=recipe))["ingredients"][0]["product_id"] == product

        today = date.today().isoformat()
        entry = int((await call("add_to_meal_plan", day=today, recipe_id=recipe))["created_object_id"])
        assert entry in [e["entry_id"] for e in await call("get_meal_plan")]
        await call("remove_from_meal_plan", entry_id=entry)
        await call("consume_recipe", recipe_id=recipe)
        assert await call("get_stock", search=stamp) == []

    run(scenario)


def test_generic_tools_and_errors(tmp_path):
    async def scenario(client, call):
        assert any(e["path"] == "/chores" for e in await call("describe_api", search="chores"))
        assert await call("api_get", path="/chores")
        assert await call("list_objects", entity="batteries", limit=2)

        name = f"Place {os.urandom(4).hex()}"
        new = int((await call("create_object", entity="locations", fields={"name": name}))["created_object_id"])
        await call("update_object", entity="locations", object_id=new, fields={"description": "x"})
        await call("delete_object", entity="locations", object_id=new)

        picture = tmp_path / "p.png"
        picture.write_bytes(b"\x89PNG\r\n\x1a\n")
        assert (await call("upload_file", group="userfiles", file_path=str(picture)))["file_name"] == "p.png"

        for tool, args in [
            ("consume_stock", {"product_id": 999999, "amount": 1}),
            ("api_get", {"path": "/../x"}),
            ("upload_file", {"group": "userfiles", "file_path": "/etc/passwd"}),
            ("add_to_meal_plan", {"day": "2026-01-01"}),
        ]:
            assert (await client.call_tool(tool, args)).is_error, tool

    run(scenario)
