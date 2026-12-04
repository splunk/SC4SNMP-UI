import React, { act } from 'react';
import {expect, describe, jest, it, beforeEach} from '@jest/globals';
import api from "../api";
import {fireEvent, render, screen, within} from './custom_testing_lib/custom-testing-lib'
import "@testing-library/jest-dom"
import Manager from "../Manager";
import DiscoveryPage from "../pages/DiscoveryPage";
import {ButtonsContextProvider} from "../store/buttons-contx";
import {DiscoveryContextProvider} from "../store/discovery-contxt";
import {DiscoveryValidationContextProvider} from "../store/discovery-validation-contxt";
import {MockErrorsContextProvider} from "./mock_context_providers/MockErrorsContextProvider";

jest.mock("../styles/FontsStyles", () => ({ FontStyles: () => null }));

jest.mock("../api", () => ({
    __esModule: true,
    default: {
        get: jest.fn(),
        post: jest.fn(),
        interceptors: {
            response: { use: jest.fn() },
        },
    },
}))

function renderPage(){
    return render(
        <MockErrorsContextProvider>
            <ButtonsContextProvider>
                <DiscoveryContextProvider>
                    <DiscoveryValidationContextProvider>
                        <DiscoveryPage/>
                    </DiscoveryValidationContextProvider>
                </DiscoveryContextProvider>
            </ButtonsContextProvider>
        </MockErrorsContextProvider>
    );
}

const bannerText = /Discovery is disabled in Helm values/;

describe("DiscoveryPage", () => {
    beforeEach(() => {
        api.get.mockReset();
    });

    const mockStatus = (status, results = () => Promise.resolve({data: []})) => api.get.mockImplementation((url, config) => {
        if (url === "/auth/status") { return Promise.resolve({data: {authEnabled: false}}); }
        if (url === "/discovery/status") { return status; }
        if (url === "/discovery/count" || url === "/profiles/count") { return Promise.resolve({data: 0}); }
        if (url.startsWith("/discovery/results/")) { return results(url, config); }
        return Promise.resolve({data: []});
    });

    it("shows a banner when discovery is disabled", async () => {
        mockStatus(Promise.resolve({data: {enabled: false}}));
        await act(async () => renderPage());
        expect(screen.getByText(bannerText)).toBeInTheDocument();
    });

    it("shows no banner when discovery is enabled", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}));
        await act(async () => renderPage());
        expect(screen.queryByText(bannerText)).not.toBeInTheDocument();
    });

    it("adds 24 pixels of space above and below the discovery notice", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}));
        await act(async () => renderPage());

        const notice = screen.getByDataTest("sc4snmp:discovery:info");
        const {paddingTop, paddingBottom} = window.getComputedStyle(notice.parentElement);
        expect(paddingTop).toBe("16px");
        expect(paddingBottom).toBe("16px");
    });

    it("shows no banner when the status request fails", async () => {
        mockStatus(Promise.reject(new Error("boom")));
        await act(async () => renderPage());
        expect(screen.queryByText(bannerText)).not.toBeInTheDocument();
    });

    it("warns before saving a subnet that exceeds the worker's configured budget", async () => {
        mockStatus(Promise.resolve({data: {enabled: true, scanWarningAddressCount: 2}}));
        await act(async () => render(<Manager />));
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovery"})));
        fireEvent.click(screen.getByRole("button", {name: "Add network"}));
        const dialog = await screen.findByRole("dialog", {name: "Add network"});
        const network = within(dialog).getByPlaceholderText("10.0.0.0/24");

        fireEvent.change(network, {target: {value: "192.0.2.0/30"}});
        expect(within(dialog).queryByText(/may take longer to scan/)).not.toBeInTheDocument();
        fireEvent.change(network, {target: {value: "192.0.2.0/29"}});
        expect(within(dialog).getByText(/may take longer to scan/)).toBeInTheDocument();
        expect(api.post).not.toHaveBeenCalled();
    });

    it("paginates saved devices and resets the page when filtering by a retained entry", async () => {
        const lastSeen = "2026-11-26T12:30:00+00:00";
        const device = {
            _id: "sighting-1", key: "retired-lan", ip: "2001:db8::1", subnet: "2001:db8::/64",
            port: "161", version: "3", group: "routers", secret: "snmpv3-secret-name",
            community: "", lastSeen,
        };
        const sightings = [device, {...device, _id: "sighting-2", group: "lab", secret: null, lastSeen: null}];
        mockStatus(Promise.resolve({data: {enabled: false}}), (url, config) => {
            if (url === "/discovery/results/entries") { return Promise.resolve({data: ["retired-lan"]}); }
            if (url === "/discovery/results/count") {
                return Promise.resolve({data: config.params.entry ? sightings.length : 21});
            }
            if (url === "/discovery/results/2/20") {
                return Promise.resolve({data: [{...device, _id: "other", ip: "10.0.0.1", key: "other-lan"}]});
            }
            return Promise.resolve({data: sightings});
        });

        await act(async () => renderPage());
        expect(screen.getByRole("tab", {name: "Discovery entries"})).toHaveAttribute("aria-selected", "true");
        expect(api.get).not.toHaveBeenCalledWith("/discovery/results/entries");

        fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"}));
        const resultsPanel = screen.getByRole("tabpanel", {name: "Discovered devices"});
        const table = await within(resultsPanel).findByRole("table");
        expect(within(table).getByRole("columnheader", {name: /Last seen/})).toBeInTheDocument();
        expect(within(table).getAllByText("2001:db8::1")).toHaveLength(2);
        expect(within(table).getByText("routers")).toBeInTheDocument();
        expect(within(table).getByText("lab")).toBeInTheDocument();
        expect(within(table).getAllByTitle(lastSeen)[0]).toHaveAttribute("datetime", lastSeen);
        const [, labRow] = within(table).getAllByDataTest("sc4snmp:discovery-result-row");
        const optionalCells = within(labRow).getAllByRole("cell").slice(-3);
        expect(optionalCells.map((cell) => cell.textContent.trim())).toEqual(["", "", ""]);

        fireEvent.click(screen.getByRole("button", {name: "Go to next page"}));
        await screen.findByText("10.0.0.1");
        expect(api.get).toHaveBeenCalledWith("/discovery/results/2/20", {params: {entry: ""}});

        fireEvent.click(screen.getByRole("combobox", {name: /Entry.*All/}));
        fireEvent.click(await screen.findByText("retired-lan"));
        expect(await screen.findByText("lab")).toBeInTheDocument();
        expect(api.get).toHaveBeenCalledWith("/discovery/results/count", {params: {entry: "retired-lan"}});
        expect(api.get).toHaveBeenCalledWith("/discovery/results/1/20", {params: {entry: "retired-lan"}});
        expect(screen.queryByText("10.0.0.1")).not.toBeInTheDocument();
    });

    it("shows an empty state before the first devices are saved", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}), (url) => (
            Promise.resolve({data: url === "/discovery/results/count" ? 0 : []})
        ));

        await act(async () => renderPage());
        fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"}));

        expect(await screen.findByText("No discovered devices are saved yet.")).toBeInTheDocument();
    });

    it("switches to Discovery entries and opens the add form from Discovered devices", async () => {
        mockStatus(Promise.resolve({data: {enabled: true}}), (url) => (
            Promise.resolve({data: url === "/discovery/results/count" ? 0 : []})
        ));
        await act(async () => render(<Manager />));
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovery"})));
        const entriesTab = screen.getByRole("tab", {name: "Discovery entries"});
        await act(async () => fireEvent.click(screen.getByRole("tab", {name: "Discovered devices"})));
        expect(entriesTab).toHaveAttribute("aria-selected", "false");

        fireEvent.click(screen.getByRole("button", {name: "Add network"}));

        expect(await screen.findByRole("dialog", {name: "Add network"})).toBeInTheDocument();
        expect(entriesTab).toHaveAttribute("aria-selected", "true");
    });
});
