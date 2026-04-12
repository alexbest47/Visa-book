"""Playwright-based monitor: navigates the italyvms.com multi-step form
and extracts available appointment dates from the calendar."""

import logging
from playwright.async_api import async_playwright, Page
from playwright.async_api import TimeoutError as PlaywrightTimeout

import form_data

logger = logging.getLogger(__name__)

STEP_TIMEOUT = 30_000  # ms


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

async def _fill_field(page: Page, name: str, value: str):
    loc = page.locator(f'[name="{name}"]')
    await loc.wait_for(state="attached", timeout=STEP_TIMEOUT)
    tag = await loc.evaluate("el => el.tagName.toLowerCase()")
    if tag == "select":
        await loc.select_option(value)
    elif tag in ("input", "textarea"):
        input_type = await loc.get_attribute("type") or "text"
        if input_type == "checkbox":
            if not await loc.is_checked():
                await loc.check()
        elif input_type == "radio":
            await page.locator(f'[name="{name}"][value="{value}"]').check()
        else:
            await loc.fill(value)
    else:
        await loc.fill(value)


async def _click_next(page: Page):
    # Try multiple selectors — the site may use various button types
    selectors = [
        'input[type="submit"]',
        'button[type="submit"]',
        'input[type="button"][value*="Next"]',
        'input[type="button"][value*="next"]',
        'button:has-text("Next")',
        'a:has-text("Next")',
        'input[value="Next"]',
        'input[value="next"]',
        'input[value="NEXT"]',
        '.next-btn',
        '.btn-next',
        '#next',
        'button:has-text("Далее")',
        'input[value="Далее"]',
    ]
    for sel in selectors:
        loc = page.locator(sel).last
        if await loc.count() > 0 and await loc.is_visible():
            await loc.click()
            await page.wait_for_load_state("networkidle", timeout=STEP_TIMEOUT)
            return

    # Fallback: click any visible button/input that looks like a submit
    fallback = page.locator(
        'button, input[type="button"], input[type="submit"]'
    ).last
    await fallback.wait_for(state="visible", timeout=STEP_TIMEOUT)
    await fallback.click()
    await page.wait_for_load_state("networkidle", timeout=STEP_TIMEOUT)


async def _check_validation_error(page: Page, step_name: str):
    error_el = page.locator(".error, .alert-danger, .validation-error, .err")
    count = await error_el.count()
    if count > 0:
        texts = []
        for i in range(count):
            texts.append(await error_el.nth(i).inner_text())
        error_msg = "; ".join(texts)
        logger.error("Validation error at step '%s': %s", step_name, error_msg)
        raise RuntimeError(f"Validation error at step '{step_name}': {error_msg}")


async def _fill_required_fields_dynamically(page: Page):
    required = page.locator('[check="z"]')
    count = await required.count()
    for i in range(count):
        el = required.nth(i)
        name = await el.get_attribute("name")
        if not name:
            continue

        tag = await el.evaluate("el => el.tagName.toLowerCase()")
        input_type = (await el.get_attribute("type") or "text").lower()

        if tag == "select":
            current = await el.evaluate("el => el.value")
            if current and current != "" and current != "0":
                continue
            options = await el.evaluate(
                "el => Array.from(el.options).map(o => o.value).filter(v => v && v !== '')"
            )
            if options:
                value = form_data.ADDITIONAL_DEFAULTS.get(name, options[0])
                await el.select_option(value)
        elif tag in ("input", "textarea"):
            if input_type == "checkbox":
                if not await el.is_checked():
                    await el.check()
            elif input_type == "radio":
                group = page.locator(f'[name="{name}"]')
                is_any_checked = await group.evaluate_all(
                    "els => els.some(e => e.checked)"
                )
                if not is_any_checked:
                    await group.first.check()
            else:
                current = await el.input_value()
                if not current.strip():
                    default = form_data.ADDITIONAL_DEFAULTS.get(name, "-")
                    await el.fill(default)


# ---------------------------------------------------------------------------
# Step handlers (accept session dict with user data)
# ---------------------------------------------------------------------------

async def _log_page_info(page: Page, step: str):
    """Log current page title and URL for debugging."""
    title = await page.title()
    url = page.url
    logger.info("  [%s] URL=%s title=%s", step, url, title)


async def _step1_beginning(page: Page, session: dict):
    logger.info("Step 1: Beginning")
    await _log_page_info(page, "step1")
    visa_code = form_data.VISA_TYPES.get(session["visa_type"], "13")

    await _fill_field(page, "center", form_data.CENTER_MOSCOW)
    await _fill_field(page, "vtype", visa_code)
    await _fill_field(page, "num_of_person", str(session["num_persons"]))
    await _fill_field(page, "email", session["email"])
    await _fill_field(page, "pers_info", "1")
    await _fill_field(page, "mobil_info", "1")
    await _click_next(page)
    await _check_validation_error(page, "Beginning")


async def _try_fill_field(page: Page, name: str, value: str) -> bool:
    """Try to fill a field, return False if it doesn't exist."""
    loc = page.locator(f'[name="{name}"]')
    if await loc.count() == 0:
        return False
    await _fill_field(page, name, value)
    return True


async def _fill_known_fields(page: Page, session: dict, applicant: dict):
    """Try to fill all known fields that exist on the current page."""
    citizenship = applicant.get("citizenship", form_data.CITIZENSHIP_RUSSIA)

    known = {
        # Accept checkboxes
        "process_accept": "1",
        "center_accept": "1",
        "pers_info": "1",
        "mobil_info": "1",
        # Trip dates
        "s_date": session.get("trip_start", ""),
        "f_date": session.get("trip_end", ""),
        # Passport data (cyrillic field names!)
        form_data.FIELD_CITIZENSHIP: citizenship,
        "rulname": applicant.get("rulname", applicant.get("lname", "")),
        "rufname": applicant.get("rufname", applicant.get("fname", "")),
        "birthdate": applicant.get("birthdate", ""),
        "gender": str(applicant.get("gender", "1")),
        "doctype": form_data.DOCTYPE_ORDINARY,
        "rupassnum": applicant.get("passnum", ""),
        "lname": applicant.get("lname", ""),
        "fname": applicant.get("fname", ""),
        "passdate": applicant.get("passdate", ""),
        "passtill": applicant.get("passtill", ""),
        "passwhere": citizenship,
        form_data.FIELD_HOME_CITIZENSHIP: citizenship,
        "homecity": "Moscow",
        "homeaddress": session.get("address", "-"),
        "homepostal": session.get("postal", "119017"),
        "appemail": session.get("email", ""),
        "appphone": session.get("phone", ""),
    }

    filled = 0
    for name, value in known.items():
        if value and await _try_fill_field(page, name, value):
            filled += 1

    return filled


async def _navigate_to_calendar(page: Page, session: dict, applicant: dict):
    """After Step 1, adaptively fill pages and click Next until calendar."""
    max_pages = 15

    for step in range(1, max_pages + 1):
        page_html = await page.content()

        if _is_calendar_page(page_html):
            url = page.url
            title = await page.title()
            logger.info(
                "Reached calendar at step %d (URL=%s title=%s)",
                step, url, title,
            )
            return

        await _log_page_info(page, f"adaptive-{step}")

        # Fill any known fields present on this page
        filled_known = await _fill_known_fields(page, session, applicant)
        logger.info("  Filled %d known field(s)", filled_known)

        # Fill remaining required fields dynamically
        await _fill_required_fields_dynamically(page)

        await _click_next(page)
        await _check_validation_error(page, f"Step {step}")

    raise RuntimeError("Exceeded max pages without reaching calendar")


def _is_calendar_page(html: str) -> bool:
    """Detect the APPOINTMENT CALENDAR page, not regular date input fields.

    The appointment page has specific markers that distinguish it from
    pages with regular jQuery UI datepicker date inputs (trip dates, etc.).
    We require BOTH a datepicker element AND an appointment-related heading.
    """
    html_lower = html.lower()

    # Strong markers: text that only appears on the appointment page
    appointment_markers = [
        "choice of the appointment",
        "choice of appointment",
        "appointment date",
        "select a date for your appointment",
        "available dates",
        "choose your appointment",
        # Russian variants
        "\u0432\u044b\u0431\u043e\u0440 \u0434\u0430\u0442\u044b \u0437\u0430\u043f\u0438\u0441\u0438",
        "\u0432\u044b\u0431\u0435\u0440\u0438\u0442\u0435 \u0434\u0430\u0442\u0443",
        "\u0434\u0430\u0442\u0430 \u0437\u0430\u043f\u0438\u0441\u0438",
    ]

    # If a strong appointment marker is found, it's definitely the calendar
    if any(m in html_lower for m in appointment_markers):
        return True

    # Weak check: datepicker is present BUT none of the form input fields
    # from earlier steps exist. If we still see form fields like s_date,
    # lname, etc. — it's NOT the calendar page.
    has_datepicker = "ui-datepicker" in html_lower
    earlier_step_fields = [
        'name="s_date"', 'name="f_date"',
        'name="lname"', 'name="fname"',
        'name="center"', 'name="vtype"',
        'name="process_accept"', 'name="center_accept"',
        'name="email"', 'name="rupassnum"',
    ]
    has_form_fields = any(f in html for f in earlier_step_fields)

    if has_datepicker and not has_form_fields:
        return True

    return False


# ---------------------------------------------------------------------------
# Calendar parsing
# ---------------------------------------------------------------------------

async def _extract_available_dates(page: Page) -> list[str]:
    dates: list[str] = []
    datepicker_present = await page.locator(".ui-datepicker").count() > 0

    if datepicker_present:
        dates = await page.evaluate("""() => {
            const results = [];
            const pickers = document.querySelectorAll('.ui-datepicker');
            for (const picker of pickers) {
                const titleEl = picker.querySelector('.ui-datepicker-title');
                if (!titleEl) continue;
                const monthText = (titleEl.querySelector('.ui-datepicker-month')?.textContent || '').trim();
                const yearText = (titleEl.querySelector('.ui-datepicker-year')?.textContent || '').trim();
                const mn = {
                    'January':'01','February':'02','March':'03','April':'04',
                    'May':'05','June':'06','July':'07','August':'08',
                    'September':'09','October':'10','November':'11','December':'12',
                    'Январь':'01','Февраль':'02','Март':'03','Апрель':'04',
                    'Май':'05','Июнь':'06','Июль':'07','Август':'08',
                    'Сентябрь':'09','Октябрь':'10','Ноябрь':'11','Декабрь':'12'
                };
                const month = mn[monthText] || '01';
                for (const a of picker.querySelectorAll('td[data-handler="selectDay"] a')) {
                    results.push(a.textContent.trim().padStart(2,'0') + '.' + month + '.' + yearText);
                }
            }
            return results;
        }""")
    else:
        dates = await page.evaluate("""() => {
            const r = [];
            for (const c of document.querySelectorAll(
                'table.calendar td:not(.disabled):not(.unavailable):not(.ui-state-disabled)'
            )) {
                const a = c.querySelector('a');
                if (a) r.push(a.getAttribute('data-date') || a.getAttribute('title') || a.textContent.trim());
            }
            return r.filter(Boolean);
        }""")

    if not dates:
        dates = await page.evaluate("""() => {
            const r = [];
            for (const s of document.querySelectorAll(
                '.slot-available, .date-available, a.available, [data-available="true"]'
            )) r.push(s.getAttribute('data-date') || s.textContent.trim());
            return r.filter(Boolean);
        }""")

    logger.info("Found %d available date(s)", len(dates))
    return dates


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------

async def check_slots(session: dict) -> list[str]:
    """Navigate the form using session data and return available dates.

    Args:
        session: dict with visa_type, num_persons, trip_start, trip_end,
                 email, phone, address, postal, applicants[].
    """
    applicant = session["applicants"][0]

    async with async_playwright() as pw:
        browser = await pw.chromium.launch(headless=True)
        ctx = await browser.new_context(
            locale="en-US",
            user_agent=(
                "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/124.0.0.0 Safari/537.36"
            ),
        )
        page = await ctx.new_page()

        try:
            logger.info("Opening italyvms.com form...")
            try:
                await page.goto(
                    f"{form_data.BASE_URL}?lang=en",
                    wait_until="networkidle",
                    timeout=STEP_TIMEOUT,
                )
            except PlaywrightTimeout:
                raise ConnectionError("italyvms.com is unreachable or too slow")

            await page.wait_for_timeout(2000)

            await _step1_beginning(page, session)
            await _navigate_to_calendar(page, session, applicant)

            return await _extract_available_dates(page)

        except PlaywrightTimeout as exc:
            logger.error("Timeout: %s", exc)
            try:
                await page.screenshot(path="/tmp/vms_timeout_debug.png")
            except Exception:
                pass
            raise TimeoutError(str(exc)) from exc

        except ConnectionError:
            raise

        except Exception as exc:
            logger.error("Error: %s", exc)
            try:
                await page.screenshot(path="/tmp/vms_error_debug.png")
            except Exception:
                pass
            raise

        finally:
            await browser.close()
