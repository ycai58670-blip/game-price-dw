import os
import json
import logging

import requests


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s"
)

API_BASE = "https://api.rawg.io/api"
API_KEY = os.getenv("RAWG_API_KEY")


def fetch_json(endpoint, params=None):
    if not API_KEY:
        raise RuntimeError("未设置 RAWG_API_KEY 环境变量")

    query_params = {
        **(params or {}),
        "key": API_KEY,
    }

    try:
        response = requests.get(
            f"{API_BASE}/{endpoint}",
            params=query_params,
            timeout=30,
        )
    except requests.RequestException:
        raise RuntimeError("RAWG API 网络连接失败") from None

    if response.status_code == 401:
        raise RuntimeError("API Key 无效或认证失败")

    if response.status_code == 403:
        raise RuntimeError("API 访问被拒绝")

    if response.status_code == 429:
        raise RuntimeError("API 请求达到限流限制，请稍后重试")

    if response.status_code != 200:
        raise RuntimeError(
            f"请求失败，HTTP状态码：{response.status_code}"
        )

    return response.json()


def search_game(game_name):
    return fetch_json(
        "games",
        {
            "search": game_name,
            "search_exact": "true",
            "page_size": 5,
        }
    ).get("results", [])


def get_game_details(rawg_id):
    return fetch_json(f"games/{rawg_id}")


def parse_game(game):
    return {
        "rawg_id": game.get("id"),
        "game_name": game.get("name"),
        "slug": game.get("slug"),

        # 评分信息
        "rawg_rating": game.get("rating"),
        "rawg_rating_count": game.get("ratings_count"),
        "rawg_rating_distribution": game.get("ratings"),
        "metacritic_score": game.get("metacritic"),

        # 游戏基础信息
        "release_date": game.get("released"),
        "playtime": game.get("playtime"),
        "image_url": game.get("background_image"),

        # 游戏类型
        "genres": [
            item["name"]
            for item in game.get("genres", [])
        ],

        # 游戏标签
        "tags": [
            item["name"]
            for item in game.get("tags", [])
        ],

        # 支持平台
        "platforms": [
            item["platform"]["name"]
            for item in game.get("platforms", [])
        ],

        # 开发商
        "developers": [
            item["name"]
            for item in game.get("developers", [])
        ],

        # 发行商
        "publishers": [
            item["name"]
            for item in game.get("publishers", [])
        ],

        # 商店信息
        "stores": [
            item["store"]["name"]
            for item in game.get("stores", [])
            if item.get("store")
        ],

        # 游戏信息来源
        "source": "RAWG",
        "source_url": (
            f"https://rawg.io/games/{game['slug']}"
            if game.get("slug")
            else None
        )
    }


def main():
    test_games = [
        "Portal 2",
        "Slime Rancher",
        "Graveyard Keeper",
        "Disco Elysium",
    ]

    success_count = 0

    for game_name in test_games:
        logging.info("正在查询游戏：%s", game_name)

        try:
            candidates = search_game(game_name)

            # 测试阶段仅接受名称一致的唯一结果
            exact_matches = [
                game for game in candidates
                if game.get("name", "").casefold()
                == game_name.casefold()
            ]

            if len(exact_matches) != 1:
                logging.warning(
                    "未找到唯一的精确匹配：%s",
                    game_name
                )

                # 输出候选，便于人工核验
                for candidate in candidates:
                    print({
                        "id": candidate.get("id"),
                        "name": candidate.get("name"),
                        "released": candidate.get("released"),
                    })

                continue

            rawg_id = exact_matches[0]["id"]

            details = get_game_details(rawg_id)
            parsed = parse_game(details)

            print("\n" + "=" * 60)

            print(json.dumps(
                parsed,
                indent=4,
                ensure_ascii=False,
            ))

            success_count += 1

        except RuntimeError as exc:
            logging.error("%s", exc)
            break

    print("\n" + "=" * 60)
    print(f"成功查询游戏：{success_count}/{len(test_games)}")

    if success_count > 0:
        print("RAWG API 接口连接成功")
    else:
        print("尚未成功获取游戏详情，请检查配置或日志")


if __name__ == "__main__":
    main()