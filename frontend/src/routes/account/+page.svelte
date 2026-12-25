<script lang="ts">
	import Seo from '#lib/components/layout/Seo.svelte';
	import BackButton from '#lib/components/layout/BackButton.svelte';
	import ApiKeys from '#lib/components/account/ApiKeys.svelte';
    import { Badge } from "#lib/components/ui/badge/index.js";
    import * as Alert from "#lib/components/ui/alert/index.js";
    import { Button } from "#lib/components/ui/button/index.js";
    import { Input } from "#lib/components/ui/input/index.js";
    import { Separator } from "#lib/components/ui/separator/index.js";
    import * as Dialog from "#lib/components/ui/dialog/index.js";
    import { Label } from "#lib/components/ui/label/index.js";
    import { deleteAccount } from "#lib/api.js";
    import { auth, refreshAuth } from "#lib/stores/auth.js";
    import {
        addEmail,
        listEmails,
        listProviders,
        removeEmail,
        resendVerification,
        setPrimaryEmail,
        type EmailAddress,
        type ProviderAccount,
        loginWithGitHub
    } from "#lib/allauth.js";
    import { ArrowLeft, CircleAlert, CircleCheck, Clock, History, LogIn, Mail, Plus, Trash2 } from "@lucide/svelte";
    import { page } from "$app/state";
    import { DEFAULT_NEXT, navigateNext, readNext } from "#lib/utils/nextDestination.js";

    // Usually absent. Django's OIDC provider sets it when a chat client
    // connecting to the MCP server needs a session first: sign in, then go
    // back to /authorize and finish the handshake.
    const nextDestination = $derived(readNext(page.url));

    let emails = $state<EmailAddress[]>([]);
    let providers = $state<ProviderAccount[]>([]);
    let loading = $state(true);

    let newEmail = $state("");
    let isValidEmail = $derived(/^[a-zA-Z0-9._%+\-]+@[a-zA-Z0-9.\-]+\.[a-zA-Z]{2,}$/.test(newEmail));
    let busy = $state(false);
    let error = $state("");
    let notice = $state("");

    async function load() {
        loading = true;
        try {
            [emails, providers] = await Promise.all([listEmails(), listProviders()]);
        } catch (e: any) {
            error = e.message || "Failed to load account details.";
        } finally {
            loading = false;
        }
    }

    // Only sign-in status matters here: refreshing the session after a new
    // primary address mustn't reload the page's lists a second time.
    const authStatus = $derived($auth.status);
    $effect(() => {
        if (authStatus !== "authenticated") return;
        // Already signed in and only passing through: don't make them look at
        // an account page they didn't ask for.
        if (nextDestination !== DEFAULT_NEXT) {
            navigateNext(nextDestination);
            return;
        }
        load();
    });

    async function run(action: () => Promise<unknown>, successMessage: string) {
        busy = true;
        error = "";
        notice = "";
        try {
            await action();
            notice = successMessage;
            emails = await listEmails();
        } catch (e: any) {
            error = e.message || "Something went wrong. Please try again.";
        } finally {
            busy = false;
        }
    }

    // The session's user email is the primary address, and Review submits
    // under it, so the session is refreshed for the new one to take effect
    // without a reload.
    async function makePrimary(email: string) {
        await setPrimaryEmail(email);
        try {
            await refreshAuth();
        } catch {
            auth.update((a) => (a.status === "authenticated" ? { ...a, user: { ...a.user, email } } : a));
        }
    }

    // Deleting the account (GEO-92): typing the account's email is the final
    // warning. Afterwards the session is gone, so the page says so in place
    // of the signed-out view.
    let deleteOpen = $state(false);
    let deleteConfirm = $state("");
    let deleting = $state(false);
    let deleteError = $state("");
    let deleted = $state(false);
    const accountEmail = $derived($auth.status === "authenticated" ? $auth.user.email : "");
    const deleteConfirmed = $derived(
        accountEmail !== "" && deleteConfirm.trim().toLowerCase() === accountEmail.toLowerCase()
    );

    function openDelete() {
        deleteConfirm = "";
        deleteError = "";
        deleteOpen = true;
    }

    async function handleDelete() {
        if (!deleteConfirmed) return;
        deleting = true;
        deleteError = "";
        try {
            await deleteAccount(deleteConfirm.trim());
            deleted = true;
            deleteOpen = false;
            auth.set({ status: "anonymous" });
        } catch (e: any) {
            deleteError = e.message || "Couldn't delete the account. Please try again.";
        } finally {
            deleting = false;
        }
    }

    function handleAddEmail() {
        if (!isValidEmail) return;
        const email = newEmail.trim();
        run(async () => {
            await addEmail(email);
            newEmail = "";
        }, `Verification email sent to ${email}. Verifying it will also link any past requests submitted under that address.`);
    }
</script>

<Seo title="Account" noindex />

<div class="container mx-auto max-w-2xl px-4 py-8">
    <div class="mb-6">
        <BackButton />
    </div>

    {#if deleted}
        <div class="card-surface p-6 text-center" role="status">
            <h1 class="mb-2 text-h2">Account deleted</h1>
            <p class="mb-6 text-muted-foreground">
                Your account, its email addresses and its GitHub sign-in have been deleted, and
                you're signed out. Your past requests no longer carry your email address.
            </p>
            <Button href="/app">Back to GeoQuery</Button>
        </div>
    {:else if $auth.status === "loading"}
        <div class="card-surface p-6">
            <p class="text-center text-muted-foreground">Loading…</p>
        </div>
    {:else if $auth.status === "anonymous"}
        <div class="card-surface p-6 text-center">
            <h1 class="mb-2 text-h2">Account</h1>
            <p class="mb-6 text-muted-foreground">Sign in to manage your account and past requests.</p>
            <Button onclick={() => loginWithGitHub(nextDestination)}>
                <LogIn />
                Sign in with GitHub
            </Button>
        </div>
    {:else}
        <div class="card-surface p-6">
            <h1 class="mb-6 text-h2">Account</h1>

            {#if providers.length > 0}
                <div class="mb-6 flex flex-wrap items-center gap-2">
                    {#each providers as account}
                        <Badge variant="secondary" class="gap-1.5 py-1">
                            {account.provider.name}: {account.display}
                        </Badge>
                    {/each}
                </div>
            {/if}

            <Separator class="mb-6" />

            <h2 class="mb-1 text-h4">Email addresses</h2>
            <p class="mb-4 text-sm text-muted-foreground">
                Used GeoQuery before? Add and verify an email address you submitted requests
                with, and those requests will be linked to your account automatically.
            </p>

            {#if loading}
                <p class="text-muted-foreground">Loading…</p>
            {:else}
                <div class="space-y-2">
                    {#each emails as item (item.email)}
                        <div class="flex flex-wrap items-center justify-between gap-2 rounded-md border p-3">
                            <div class="flex min-w-0 items-center gap-2">
                                <Mail class="h-4 w-4 shrink-0 text-muted-foreground" />
                                <span class="truncate text-sm font-bold">{item.email}</span>
                                {#if item.primary}
                                    <Badge>primary</Badge>
                                {/if}
                                {#if item.verified}
                                    <Badge variant="success"><CircleCheck aria-hidden="true" />verified</Badge>
                                {:else}
                                    <Badge variant="warning"><Clock aria-hidden="true" />unverified</Badge>
                                {/if}
                            </div>
                            <div class="flex shrink-0 gap-1">
                                {#if !item.verified}
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        disabled={busy}
                                        onclick={() => run(() => resendVerification(item.email), `Verification email re-sent to ${item.email}.`)}
                                    >
                                        Resend
                                    </Button>
                                {/if}
                                {#if item.verified && !item.primary}
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        disabled={busy}
                                        onclick={() => run(() => makePrimary(item.email), `${item.email} is now your primary address.`)}
                                    >
                                        Make primary
                                    </Button>
                                {/if}
                                {#if !item.primary}
                                    <Button
                                        variant="ghost"
                                        size="sm"
                                        class="text-destructive hover:text-destructive"
                                        disabled={busy}
                                        onclick={() => run(() => removeEmail(item.email), `${item.email} removed.`)}
                                    >
                                        Remove
                                    </Button>
                                {/if}
                            </div>
                        </div>
                    {/each}
                </div>

                <form
                    class="mt-4 flex gap-2"
                    onsubmit={(e) => {
                        e.preventDefault();
                        handleAddEmail();
                    }}
                >
                    <Input
                        type="email"
                        bind:value={newEmail}
                        placeholder="another@email.com"
                        aria-label="Email address to add"
                        class="flex-1"
                    />
                    <Button type="submit" disabled={!isValidEmail || busy}>
                        <Plus />
                        Add email
                    </Button>
                </form>

                {#if notice}
                    <Alert.Root variant="success" role="status" class="mt-4">
                        <CircleCheck />
                        <Alert.Description>{notice}</Alert.Description>
                    </Alert.Root>
                {/if}
                {#if error}
                    <Alert.Root variant="destructive" class="mt-4">
                        <CircleAlert />
                        <Alert.Description>{error}</Alert.Description>
                    </Alert.Root>
                {/if}
            {/if}
        </div>

        <a
            href="/requests"
            class="card-surface mt-4 flex items-center gap-3 px-5 py-3 transition-colors hover:bg-muted/50"
        >
            <History class="h-5 w-5 shrink-0 text-muted-foreground" />
            <div class="flex-1">
                <p class="text-sm font-bold">My Requests</p>
                <p class="text-sm text-muted-foreground">View requests linked to your account</p>
            </div>
            <ArrowLeft class="h-4 w-4 rotate-180 text-muted-foreground" />
        </a>

        <ApiKeys />

        <div class="card-surface mt-4 p-6">
            <h2 class="mb-1 text-h4">Delete account</h2>
            <p class="mb-4 text-sm text-muted-foreground">
                Deletes your account, its email addresses, API keys and GitHub sign-in. GeoQuery keeps
                your requests for its usage statistics, with your email address replaced so they
                no longer identify you, and you won't be able to see them under My Requests.
                This can't be undone.
            </p>
            <Button variant="outline" class="text-destructive hover:text-destructive" onclick={openDelete}>
                <Trash2 />
                Delete account…
            </Button>
        </div>

        <Dialog.Root bind:open={deleteOpen}>
            <Dialog.Content>
                <Dialog.Header>
                    <Dialog.Title>Delete your account?</Dialog.Title>
                    <Dialog.Description>
                        Your account, its email addresses, API keys and GitHub sign-in are deleted, and
                        your requests stop being linked to you. This can't be undone.
                    </Dialog.Description>
                </Dialog.Header>
                <form
                    class="grid gap-4"
                    onsubmit={(e) => {
                        e.preventDefault();
                        handleDelete();
                    }}
                >
                    <div class="grid gap-2">
                        <Label for="delete-confirm">
                            <span>Type <span class="font-bold">{accountEmail}</span> to confirm</span>
                        </Label>
                        <Input
                            id="delete-confirm"
                            type="email"
                            autocomplete="off"
                            bind:value={deleteConfirm}
                            disabled={deleting}
                        />
                    </div>
                    {#if deleteError}
                        <Alert.Root variant="destructive">
                            <CircleAlert />
                            <Alert.Description>{deleteError}</Alert.Description>
                        </Alert.Root>
                    {/if}
                    <Dialog.Footer>
                        <Button type="button" variant="outline" onclick={() => (deleteOpen = false)} disabled={deleting}>
                            Cancel
                        </Button>
                        <Button type="submit" variant="destructive" disabled={!deleteConfirmed || deleting}>
                            {deleting ? "Deleting…" : "Delete account"}
                        </Button>
                    </Dialog.Footer>
                </form>
            </Dialog.Content>
        </Dialog.Root>
    {/if}
</div>
