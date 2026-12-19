import re
import time
import urllib.parse

from lxml import etree

from ..base.web import (
    check_url,
    get_amazon_data,
    get_big_pic_by_google,
    get_imgsize,
)
from ..config.enums import HDPicSource
from ..models.log_buffer import LogBuffer
from ..models.types import CrawlersResult, OtherInfo
from ..utils import convert_half, get_used_time
from .artwork_context import ArtworkContext


async def get_big_pic_by_amazon(result: CrawlersResult, originaltitle_amazon: str, actor_amazon: list[str]) -> str:
    if not originaltitle_amazon or not actor_amazon:
        return ""
    hd_pic_url = ""
    originaltitle_amazon = re.sub(r"【.*】", "", originaltitle_amazon)
    originaltitle_amazon_list = [originaltitle_amazon]
    for originaltitle_amazon in originaltitle_amazon_list:
        # 需要两次urlencode，nb_sb_noss表示无推荐来源
        url_search = (
            "https://www.amazon.co.jp/black-curtain/save-eligibility/black-curtain?returnUrl=/s?k="
            + urllib.parse.quote_plus(urllib.parse.quote_plus(originaltitle_amazon.replace("&", " ") + " [DVD]"))
            + "&ref=nb_sb_noss"
        )
        success, html_search = await get_amazon_data(url_search)

        # 没有结果，尝试拆词，重新搜索
        if (
            not success
            or "キーワードが正しく入力されていても一致する商品がない場合は、別の言葉をお試しください。" in html_search
            and len(originaltitle_amazon_list) < 2
        ):
            for each_name in originaltitle_amazon.split(" "):
                if each_name not in originaltitle_amazon_list and (
                    len(each_name) > 8
                    or (not each_name.encode("utf-8").isalnum() and len(each_name) > 4)
                    and each_name not in actor_amazon
                ):
                    originaltitle_amazon_list.append(each_name)
            continue

        # 有结果时，检查结果
        if result and html_search:
            html = etree.fromstring(html_search, etree.HTMLParser())
            originaltitle_amazon_half = convert_half(originaltitle_amazon)
            originaltitle_amazon_half_no_actor = originaltitle_amazon_half

            # 标题缩短匹配（如无结果，则使用缩小标题再次搜索）
            if "検索に一致する商品はありませんでした。" in html_search and len(originaltitle_amazon_list) < 2:
                short_originaltitle_amazon = html.xpath(
                    '//div[@class="a-section a-spacing-base a-spacing-top-base"]/span[@class="a-size-base a-color-base"]/text()'
                )
                if short_originaltitle_amazon:
                    short_originaltitle_amazon = short_originaltitle_amazon[0].upper().replace(" DVD", "")
                    if short_originaltitle_amazon in originaltitle_amazon.upper():
                        originaltitle_amazon_list.append(short_originaltitle_amazon)
                        short_originaltitle_amazon = convert_half(short_originaltitle_amazon)
                        if short_originaltitle_amazon in originaltitle_amazon_half:
                            originaltitle_amazon_half = short_originaltitle_amazon
                for each_name in originaltitle_amazon.split(" "):
                    if each_name not in originaltitle_amazon_list and (
                        len(each_name) > 8
                        or (not each_name.encode("utf-8").isalnum() and len(each_name) > 4)
                        and each_name not in actor_amazon
                    ):
                        originaltitle_amazon_list.append(each_name)

            # 标题不带演员名匹配
            for each_actor in actor_amazon:
                originaltitle_amazon_half_no_actor = originaltitle_amazon_half_no_actor.replace(each_actor.upper(), "")

            # 检查搜索结果
            actor_result_list = set()
            title_result_list = []
            # s-card-container s-overflow-hidden aok-relative puis-wide-grid-style puis-wide-grid-style-t2 puis-expand-height puis-include-content-margin puis s-latency-cf-section s-card-border
            pic_card = html.xpath('//div[@class="a-section a-spacing-base"]')
            for each in pic_card:  # tek-077
                pic_ver_list = each.xpath(
                    'div//a[@class="a-size-base a-link-normal s-underline-text s-underline-link-text s-link-style a-text-bold"]/text()'
                )
                pic_title_list = each.xpath(
                    'div//h2[@class="a-size-base-plus a-spacing-none a-color-base a-text-normal"]/span/text()'
                )
                pic_url_list = each.xpath('div//div[@class="a-section aok-relative s-image-square-aspect"]/img/@src')
                detail_url_list = each.xpath('div//a[@class="a-link-normal s-no-outline"]/@href')
                if len(pic_ver_list) and len(pic_url_list) and (len(pic_title_list) and len(detail_url_list)):
                    pic_ver = pic_ver_list[0]  # 图片版本
                    pic_title = pic_title_list[0]  # 图片标题
                    pic_url = pic_url_list[0]  # 图片链接
                    detail_url = detail_url_list[0]  # 详情页链接（有时带有演员名）
                    if pic_ver in ["DVD", "Software Download"] and ".jpg" in pic_url:  # 无图时是.gif
                        pic_title_half = convert_half(re.sub(r"【.*】", "", pic_title))
                        pic_title_half_no_actor = pic_title_half
                        for each_actor in actor_amazon:
                            pic_title_half_no_actor = pic_title_half_no_actor.replace(each_actor, "")

                        # 判断标题是否命中
                        if (
                            originaltitle_amazon_half[:15] in pic_title_half
                            or originaltitle_amazon_half_no_actor[:15] in pic_title_half_no_actor
                        ):
                            detail_url = urllib.parse.unquote_plus(detail_url)
                            temp_title = re.findall(r"(.+)keywords=", detail_url)
                            temp_detail_url = (
                                temp_title[0] + pic_title_half if temp_title else detail_url + pic_title_half
                            )
                            url = re.sub(r"\._[_]?AC_[^\.]+\.", ".", pic_url)

                            # 判断演员是否在标题里，避免同名标题误匹配 MOPP-023
                            for each_actor in actor_amazon:
                                if each_actor in temp_detail_url:
                                    actor_result_list.add(url)
                                    if "写真付き" not in pic_title:  # NACR-206
                                        w, h = await get_imgsize(url)
                                        if w > 600 or not w:
                                            hd_pic_url = url
                                            return hd_pic_url
                                        else:
                                            result.poster = pic_url  # 用于 Google 搜图
                                            result.poster_from = "Amazon"
                                    break
                            else:
                                title_result_list.append([url, "https://www.amazon.co.jp" + detail_url])

            # 命中演员有多个结果时返回最大的（不等于1759/1758）
            if len(actor_result_list):
                pic_w = 0
                for each in actor_result_list:
                    new_pic_w, _ = await get_imgsize(each)
                    if new_pic_w > pic_w:
                        if new_pic_w >= 1770 or (1750 > new_pic_w > 600):  # 不要小图 FCDSS-001，截短的图（1758/1759）
                            pic_w = new_pic_w
                            hd_pic_url = each
                        else:
                            result.poster = each  # 用于 Google 搜图
                            result.poster_from = "Amazon"

                if hd_pic_url:
                    return hd_pic_url

            # 当搜索结果命中了标题，没有命中演员时，尝试去详情页获取演员信息
            elif (
                len(title_result_list) <= 20
                and "s-pagination-item s-pagination-next s-pagination-button s-pagination-separator" not in html_search
            ):
                for each in title_result_list[:4]:
                    try:
                        url_new = "https://www.amazon.co.jp" + re.findall(r"(/dp/[^/]+)", each[1])[0]
                    except Exception:
                        url_new = each[1]
                    success, html_detail = await get_amazon_data(url_new)
                    if success and html_detail:
                        html = etree.fromstring(html_detail, etree.HTMLParser())
                        detail_actor = str(html.xpath('//span[@class="author notFaded"]/a/text()')).replace(" ", "")
                        detail_info_1 = str(
                            html.xpath('//ul[@class="a-unordered-list a-vertical a-spacing-mini"]//text()')
                        ).replace(" ", "")
                        detail_info_2 = str(
                            html.xpath('//div[@id="detailBulletsWrapper_feature_div"]//text()')
                        ).replace(" ", "")
                        detail_info_3 = str(html.xpath('//div[@id="productDescription"]//text()')).replace(" ", "")
                        all_info = detail_actor + detail_info_1 + detail_info_2 + detail_info_3
                        for each_actor in actor_amazon:
                            if each_actor in all_info:
                                w, h = await get_imgsize(each[0])
                                if w > 720 or not w:
                                    return each[0]
                                else:
                                    result.poster = each[0]  # 用于 Google 搜图
                                    result.poster_from = "Amazon"

            # 有很多结果时（有下一页按钮），加演员名字重新搜索
            if (
                "s-pagination-item s-pagination-next s-pagination-button s-pagination-separator" in html_search
                or len(title_result_list) > 5
            ):
                amazon_orginaltitle_actor = result.amazon_orginaltitle_actor
                if amazon_orginaltitle_actor and amazon_orginaltitle_actor not in originaltitle_amazon:
                    originaltitle_amazon_list.append(f"{originaltitle_amazon} {amazon_orginaltitle_actor}")

    return hd_pic_url


async def _get_big_thumb(result: CrawlersResult, other: OtherInfo, context: ArtworkContext):
    """
    获取背景大图：
    1，官网图片
    2，Amazon 图片
    3，Google 搜图
    """
    start_time = time.time()
    if "thumb" not in context.config.download_hd_pics:
        return
    number = result.number
    letters = result.letters
    number_lower_line = number.lower()
    number_lower_no_line = number_lower_line.replace("-", "")
    thumb_width = 0

    # faleno.jp 番号检查，都是大图，返回即可
    if result.thumb_from in ["faleno", "dahlia"]:
        if result.thumb:
            LogBuffer.log().write(f"\n 🖼 HD Thumb found! ({result.thumb_from})({get_used_time(start_time)}s)")
        other.poster_big = True
        return result

    # prestige 图片有的是大图，需要检测图片分辨率
    elif result.thumb_from in ["prestige", "mgstage"]:
        if result.thumb:
            thumb_width, h = await get_imgsize(result.thumb)

    # 片商官网查询
    elif HDPicSource.OFFICIAL in context.config.download_hd_pics:
        # faleno.jp 番号检查
        if re.findall(r"F[A-Z]{2}SS", number):
            req_url = f"https://faleno.jp/top/works/{number_lower_no_line}/"
            response, error = await context.computed.async_client.get_text(req_url)
            if response is not None:
                temp_url = re.findall(
                    r'src="((https://cdn.faleno.net/top/wp-content/uploads/[^_]+_)([^?]+))\?output-quality=', response
                )
                if temp_url:
                    result.thumb = temp_url[0][0]
                    result.poster = temp_url[0][1] + "2125.jpg"
                    result.thumb_from = "faleno"
                    result.poster_from = "faleno"
                    other.poster_big = True
                    trailer_temp = re.findall(r'class="btn09"><a class="pop_sample" href="([^"]+)', response)
                    if trailer_temp:
                        result.trailer = trailer_temp[0]
                        result.trailer_from = "faleno"
                    LogBuffer.log().write(f"\n 🖼 HD Thumb found! (faleno)({get_used_time(start_time)}s)")
                    return result

        # km-produce.com 番号检查
        number_letter = letters.lower()
        kmp_key = ["vrkm", "mdtm", "mkmp", "savr", "bibivr", "scvr", "slvr", "averv", "kbvr", "cbikmv"]
        prestige_key = ["abp", "abw", "aka", "prdvr", "pvrbst", "sdvr", "docvr"]
        if number_letter in kmp_key:
            req_url = f"https://km-produce.com/img/title1/{number_lower_line}.jpg"
            real_url = await check_url(req_url)
            if real_url:
                result.thumb = real_url
                result.thumb_from = "km-produce"
                LogBuffer.log().write(f"\n 🖼 HD Thumb found! (km-produce)({get_used_time(start_time)}s)")
                return result

        # www.prestige-av.com 番号检查
        elif number_letter in prestige_key:
            number_num = re.findall(r"\d+", number)[0]
            if number_letter == "abw" and int(number_num) > 280:
                pass
            else:
                req_url = f"https://www.prestige-av.com/api/media/goods/prestige/{number_letter}/{number_num}/pb_{number_lower_line}.jpg"
                if number_letter == "docvr":
                    req_url = f"https://www.prestige-av.com/api/media/goods/doc/{number_letter}/{number_num}/pb_{number_lower_line}.jpg"
                if (await get_imgsize(req_url))[0] >= 800:
                    result.thumb = req_url
                    result.poster = req_url.replace("/pb_", "/pf_")
                    result.thumb_from = "prestige"
                    result.poster_from = "prestige"
                    other.poster_big = True
                    LogBuffer.log().write(f"\n 🖼 HD Thumb found! (prestige)({get_used_time(start_time)}s)")
                    return result

    # 使用google以图搜图
    pic_url = result.thumb
    if HDPicSource.GOOGLE in context.config.download_hd_pics and pic_url and result.thumb_from != "theporndb":
        thumb_url, cover_size = await get_big_pic_by_google(pic_url)
        if thumb_url and cover_size[0] > thumb_width:
            other.thumb_size = cover_size
            pic_domain = re.findall(r"://([^/]+)", thumb_url)[0]
            result.thumb_from = f"Google({pic_domain})"
            result.thumb = thumb_url
            LogBuffer.log().write(f"\n 🖼 HD Thumb found! ({result.thumb_from})({get_used_time(start_time)}s)")

    return result


async def _get_big_poster(result: CrawlersResult, other: OtherInfo, context: ArtworkContext):
    start_time = time.time()

    # 未勾选下载高清图poster时，返回
    if "poster" not in context.config.download_hd_pics:
        return

    # 如果有大图时，直接下载
    if other.poster_big and (await get_imgsize(result.poster))[1] > 600:
        result.image_download = True
        LogBuffer.log().write(f"\n 🖼 HD Poster found! ({result.poster_from})({get_used_time(start_time)}s)")
        return

    # 初始化数据
    number = result.number
    poster_url = result.poster
    hd_pic_url = ""
    poster_width = 0

    # 通过原标题去 amazon 查询
    if HDPicSource.AMAZON in context.config.download_hd_pics and result.mosaic in [
        "有码",
        "有碼",
        "流出",
        "无码破解",
        "無碼破解",
        "里番",
        "裏番",
        "动漫",
        "動漫",
    ]:
        hd_pic_url = await get_big_pic_by_amazon(result, result.originaltitle_amazon, result.actor_amazon)
        if hd_pic_url:
            result.poster = hd_pic_url
            result.poster_from = "Amazon"
        if result.poster_from == "Amazon":
            result.image_download = True

    # 通过番号去 官网 查询获取稍微大一些的封面图，以便去 Google 搜索
    if not hd_pic_url and HDPicSource.OFFICIAL in context.config.download_hd_pics and result.poster_from != "Amazon":
        letters = result.letters.upper()
        official_url = context.computed.official_websites.get(letters)
        if official_url:
            url_search = official_url + "/search/list?keyword=" + number.replace("-", "")
            html_search, error = await context.computed.async_client.get_text(url_search)
            if html_search is not None:
                poster_url_list = re.findall(r'img class="c-main-bg lazyload" data-src="([^"]+)"', html_search)
                if poster_url_list:
                    # 使用官网图作为封面去 google 搜索
                    poster_url = poster_url_list[0]
                    result.poster = poster_url
                    result.poster_from = official_url.split(".")[-2].replace("https://", "")
                    # vr作品或者官网图片高度大于500时，下载封面图开
                    if "VR" in number.upper() or (await get_imgsize(poster_url))[1] > 500:
                        result.image_download = True

    # 使用google以图搜图，放在最后是因为有时有错误，比如 kawd-943
    poster_url = result.poster
    if (
        not hd_pic_url
        and poster_url
        and HDPicSource.GOOGLE in context.config.download_hd_pics
        and result.poster_from != "theporndb"
    ):
        hd_pic_url, poster_size = await get_big_pic_by_google(poster_url, poster=True)
        if hd_pic_url:
            if "prestige" in result.poster or result.poster_from == "Amazon":
                poster_width, _ = await get_imgsize(poster_url)
            if poster_size[0] > poster_width:
                result.poster = hd_pic_url
                other.poster_size = poster_size
                pic_domain = re.findall(r"://([^/]+)", hd_pic_url)[0]
                result.poster_from = f"Google({pic_domain})"

    # 如果找到了高清链接，则替换
    if hd_pic_url:
        result.image_download = True
        LogBuffer.log().write(f"\n 🖼 HD Poster found! ({result.poster_from})({get_used_time(start_time)}s)")

    return result
